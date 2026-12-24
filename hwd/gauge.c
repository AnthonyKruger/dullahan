// RH3 diagnostic fuel gauge. No charger, calibration or kernel SOC writes.
#define _GNU_SOURCE
#include <endian.h>
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifndef DT_ROOT
#define DT_ROOT "/sys/firmware/devicetree/base/battery"
#endif
#ifndef HISTORY
#define HISTORY "/run/hwd.history"
#endif

#ifndef ROOT
#define ROOT ""
#endif
enum { POINTS = 100, SAMPLES = 6, USB_SAMPLES = 12 };

static int matches(const char *path, const char *expected)
{
    FILE *in = fopen(path, "r");
    if (!in) return 0;
    char line[64];
    int ok = fgets(line, sizeof line, in) && !strcmp(line, expected) &&
             fgetc(in) == EOF && !ferror(in);
    fclose(in);
    return ok;
}

static int paused_usb(void)
{
    return matches(ROOT "/sys/class/power_supply/usb/online", "1\n") &&
           matches(ROOT "/proc/mtk_battery_cmd/en_power_path", "1\n") &&
           matches(ROOT "/proc/mtk_battery_cmd/current_cmd", "0 1\n");
}

static const int temperatures[] = {500, 250, 100, 0, -100};

struct profile {
    uint32_t discharged[POINTS];
    int uv[POINTS];
};

static int cells(const char *format, int index, uint32_t *dst, size_t n)
{
    char path[256];
    snprintf(path, sizeof path, format, index);
    FILE *in = fopen(path, "rb");
    if (!in)
        return 0;
    int ok = fread(dst, sizeof *dst, n, in) == n && fgetc(in) == EOF && !ferror(in);
    fclose(in);
    if (ok)
        for (size_t i = 0; i < n; i++)
            dst[i] = be32toh(dst[i]);
    return ok;
}

static int profile(int index, struct profile *p)
{
    uint32_t count, temperature, rows[POINTS * 3];
    if (!cells(DT_ROOT "/TEMPERATURE_T%d", index, &temperature, 1) ||
        temperature != (uint32_t)(temperatures[index] / 10) ||
        !cells(DT_ROOT "/battery0_profile_t%d_num", index, &count, 1) ||
        count != POINTS ||
        !cells(DT_ROOT "/battery0_profile_t%d", index, rows, POINTS * 3))
        return 0;

    for (int i = 0; i < POINTS; i++) {
        uint32_t q = rows[3 * i], voltage = rows[3 * i + 1];
        if (voltage < 25000 || voltage > 50000 ||
            (i == 0 ? q != 0 : q <= p->discharged[i - 1]))
            return 0;
        p->discharged[i] = q;
        p->uv[i] = voltage * 100;
    }
    return 1;
}

struct sample {
    int temp, uv, ua;
    char status[32];
};

// Require consecutive, fresh low-current readings. Do not interpolate
// across a disconnect, a charger transition or an hwd restart.
struct reading { long seconds; int ua; };

static const char *window(struct sample *avg, struct reading *latest)
{
    FILE *in = fopen(HISTORY, "r");
    if (!in)
        return "history-missing";
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now)) {
        fclose(in);
        return "clock";
    }
    char line[512];
    long previous = 0;
    int count = 0, pending = 0, low = 5000000, high = 0;
    const char *error = "short-history";
    while (fgets(line, sizeof line, in)) {
        long t;
        if (sscanf(line, "uptime_s=%ld", &t) == 1) {
            if (pending || t < 0 || t > now.tv_sec ||
                (!count && now.tv_sec - t > 10) ||
                (count && (previous - t < 4 || previous - t > 7))) {
                error = "stale-or-discontinuous";
                break;
            }
            previous = t;
            pending = 1;
            continue;
        }
        if (strncmp(line, "battery ", 8))
            continue;
        struct sample s;
        // The status can contain spaces.
        char *end = strstr(line, " health=");
        if (!pending || !end || strcmp(end + 8, "Good\n")) {
            error = "missing-input-or-health";
            break;
        }
        *end = 0;
        if (sscanf(line, "battery tenths_C=%d uV=%d uA=%d percent=%*s status=%31[^\n]",
                   &s.temp, &s.uv, &s.ua, s.status) != 4) {
            error = "invalid-input";
            break;
        }
        pending = 0;
        if (s.temp < -100 || s.temp > 500 || s.uv < 2500000 || s.uv > 4500000 ||
            (strcmp(s.status, "Charging") && strcmp(s.status, "Full") &&
             strcmp(s.status, "Discharging") && strcmp(s.status, "Not charging"))) {
            error = "out-of-range";
            break;
        }
        if (!count && s.ua >= -10000000 && s.ua <= 10000000)
            *latest = (struct reading){previous, s.ua};
        int usb = !strcmp(s.status, "Not charging");
        int limit = usb ? 10000 : 50000;
        if (s.ua < -limit || s.ua > limit || (count && strcmp(avg->status, s.status))) {
            error = "current-or-charger-transition";
            break;
        }
        if (s.uv < low) low = s.uv;
        if (s.uv > high) high = s.uv;
        strcpy(avg->status, s.status);
        avg->temp += s.temp;
        avg->uv += s.uv;
        avg->ua += s.ua;
        if (++count == (usb ? USB_SAMPLES : SAMPLES)) {
            avg->temp /= count;
            avg->uv /= count;
            avg->ua /= count;
            error = high - low > (usb ? 10000 : 20000) ? "unstable-voltage" :
                    usb && !paused_usb() ? "usb-pause-unconfirmed" : NULL;
            break;
        }
    }
    fclose(in);
    return error;
}

static const char *estimate(struct sample s, double *percent, const char **anchor)
{
    int index = 0;
    while (s.temp < temperatures[index + 1])
        index++;
    struct profile warm, cold;
    if (!profile(index, &warm) || !profile(index + 1, &cold) ||
        memcmp(warm.discharged, cold.discharged, sizeof warm.discharged))
        return "incompatible-profile";

    double weight = (double)(s.temp - temperatures[index + 1]) /
                    (temperatures[index] - temperatures[index + 1]);
    double v[POINTS];
    double peak = 0;
    int top = 0;
    for (int i = 0; i < POINTS; i++) {
        v[i] = cold.uv[i] + weight * (warm.uv[i] - cold.uv[i]);
        if (v[i] > peak) {
            peak = v[i];
            top = i;
        }
    }

    // Include all crossings. Some curves turn upward near full or flatten
    // near empty, so an inverse lookup can have multiple solutions.
    double low = 101, high = -1;
    for (int i = 1; i < POINTS; i++) {
        double a = v[i - 1], b = v[i];
        if ((s.uv > a && s.uv > b) || (s.uv < a && s.uv < b))
            continue;
        double start = warm.discharged[i - 1], end = warm.discharged[i];
        if (a != b)
            start = end = start + (end - start) * (s.uv - a) / (b - a);
        double left = 100 * (1 - end / warm.discharged[POINTS - 1]);
        double right = 100 * (1 - start / warm.discharged[POINTS - 1]);
        if (left < low) low = left;
        if (right > high) high = right;
    }

    if (!percent)
        printf("temp_dC=%d mean_uV=%d mean_uA=%d status=%s profiles=T%d,T%d\n",
           s.temp, s.uv, s.ua, s.status, index, index + 1);
    if (s.uv > peak) {
        if (!percent)
            printf("profile_position=above-top peak_uV=%.0f excess_uV=%.0f\n", peak, s.uv - peak);
        // Rest on USB can be slightly above the measured discharge peak.
        // Use its actual depth of discharge, without extrapolating to full.
        if (strcmp(s.status, "Not charging") || s.uv - peak > 10000 || top > 2)
            return "above-profile";
        low = high = 100 * (1 - (double)warm.discharged[top] / warm.discharged[POINTS - 1]);
        *anchor = "usb-peak";
    } else if (!strcmp(s.status, "Not charging")) {
        *anchor = "usb-rest";
    } else {
        *anchor = "discharge";
    }
    if (high < 0)
        return "below-profile";
    if (high - low > 3)
        return "ambiguous-profile";
    if (percent)
        *percent = (low + high) / 2;
    else
        printf("estimated_percent=%.0f method=voltage-profile confidence=low anchor=%s\n", (low + high) / 2, *anchor);
    return NULL;
}

#define COUNTS "/run/gauge.history"
enum { KEEP = 120, LINE_SIZE = 256 };

struct counter {
    struct reading last;
    double in_ua_s, out_ua_s;
    double percent;
    const char *anchor;
    long covered, gaps;
    int capacity_mah;
};

static void interrupt_window(struct counter *c)
{
    if (c->last.seconds >= 0)
        c->gaps++;
    c->last.seconds = -1;
    c->percent = -1;
    c->anchor = NULL;
}

static void integrate(struct counter *c, struct reading next)
{
    if (c->last.seconds >= 0) {
        long dt = next.seconds - c->last.seconds;
        if (dt == 0)
            return;
        if (dt < 0 || dt > 7) {
            interrupt_window(c);
        } else {
            double a = c->last.ua, b = next.ua;
            double net = (a + b) * dt / 2;
            // Split at the interpolated zero crossing for gross totals.
            double positive = a > 0 ? a : b;
            double incoming = net > 0 ? net : 0;
            if (a * b < 0)
                incoming = dt * positive * positive / (2 * (a > b ? a - b : b - a));
            c->in_ua_s += incoming;
            c->out_ua_s += incoming - net;
            c->covered += dt;
            if (c->percent >= 0) {
                c->percent += 100 * net / (3600000.0 * c->capacity_mah);
                if (c->percent > 100) c->percent = 100;
                if (c->percent < 0) c->percent = 0;
            }
        }
    }
    c->last = next;
}

static int report(char *line, const struct counter *c)
{
    char soc[24] = "unknown";
    if (c->percent >= 0)
        snprintf(soc, sizeof soc, "%.2f", c->percent);
    int n = snprintf(line, LINE_SIZE,
        "t=%ld uA=%d covered_s=%ld gaps=%ld in_mAh=%.6f out_mAh=%.6f "
        "net_mAh=%.6f anchor=%s estimated_percent=%s assumed_mAh=%d\n",
        c->last.seconds, c->last.ua, c->covered, c->gaps, c->in_ua_s / 3600000,
        c->out_ua_s / 3600000, (c->in_ua_s - c->out_ua_s) / 3600000,
        c->percent >= 0 ? c->anchor : "none", soc, c->capacity_mah);
    return n > 0 && n < LINE_SIZE;
}

static int publish(const struct counter *c)
{
    static char rows[KEEP][LINE_SIZE];
    static int slot;
    if (!report(rows[slot], c))
        return 0;
    char path[] = COUNTS ".XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0)
        return 0;
    FILE *out = fdopen(fd, "w");
    if (!out) {
        close(fd);
        unlink(path);
        return 0;
    }
    for (int i = 0; i < KEEP; i++)
        fputs(rows[(slot + KEEP - i) % KEEP], out);
    int failed = ferror(out);
    if (fclose(out) || failed || rename(path, COUNTS)) {
        unlink(path);
        return 0;
    }
    slot = (slot + 1) % KEEP;
    return 1;
}

static int monitor(struct counter *c)
{
    int fd = open("/run/gauge.lock", O_CREAT | O_WRONLY | O_NOFOLLOW, 0600);
    if (fd < 0 || flock(fd, LOCK_EX | LOCK_NB)) {
        perror("gauge lock");
        return 1;
    }
    int first = 1;
    for (;;) {
        struct sample avg = {0};
        struct reading next = {-1, 0};
        const char *error = window(&avg, &next);
        if (first || next.seconds != c->last.seconds) {
            if (next.seconds < 0) {
                interrupt_window(c);
                c->last.ua = 0;
            } else {
                integrate(c, next);
                // Seed once per continuous interval. Never seed under charge.
                if (c->capacity_mah && c->percent < 0 && !error &&
                    (!strcmp(avg.status, "Discharging") || !strcmp(avg.status, "Not charging")))
                    estimate(avg, &c->percent, &c->anchor);
            }
            if (!publish(c)) {
                perror(COUNTS);
                return 1;
            }
            first = 0;
        }
        sleep(1);
    }
}

static int replay(struct counter *c)
{
    char line[LINE_SIZE];
    while (fgets(line, sizeof line, stdin)) {
        struct reading next;
        char extra;
        if (sscanf(line, "%ld %d %c", &next.seconds, &next.ua, &extra) != 2 ||
            next.seconds < 0 || next.seconds < c->last.seconds ||
            next.ua < -10000000 || next.ua > 10000000)
            return 1;
        integrate(c, next);
    }
    if (ferror(stdin) || c->last.seconds < 0 || !report(line, c))
        return 1;
    fputs(line, stdout);
    return 0;
}

int main(int argc, char **argv)
{
    struct counter counter = {.last.seconds = -1, .percent = -1};
    if (argc == 2 && !strcmp(argv[1], "replay"))
        return replay(&counter);
    if ((argc == 2 || argc == 3) && !strcmp(argv[1], "count")) {
        if (argc == 3) {
            char *end;
            long capacity = strtol(argv[2], &end, 10);
            if (*end || capacity < 1 || capacity > 20000)
                return 1;
            counter.capacity_mah = capacity;
        }
        return monitor(&counter);
    }
    if (argc != 1) {
        fputs("usage: gauge [count [capacity_mAh]|replay]\n", stderr);
        return 1;
    }
    struct sample avg = {0};
    struct reading latest;
    const char *error = window(&avg, &latest);
    const char *anchor = NULL;
    if (!error && strcmp(avg.status, "Discharging") && strcmp(avg.status, "Not charging"))
        error = "battery-not-resting";
    if (!error)
        error = estimate(avg, NULL, &anchor);
    if (error)
        printf("estimated_percent=unknown reason=%s\n", error);
    return error ? 2 : 0;
}
