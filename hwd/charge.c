// RH3 only. The controller owns the disable bit only while it has paused charging.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdbool.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

#ifndef ROOT
#define ROOT ""
#endif
#define RUN ROOT "/run/"
#define POWER ROOT "/sys/class/power_supply/"
#define BAT POWER "battery/"
#define ZONE ROOT "/sys/class/thermal/thermal_zone0/"
#define MTK ROOT "/proc/mtk_battery_cmd/"
#define CMD MTK "current_cmd"

enum { UNKNOWN = -1, ALLOW = 0, PAUSE = 1 };
struct policy {
    int demand;
    bool owned;
    long connected, first_sample;
    int last_usb;
};

static volatile sig_atomic_t recheck_requested;

static void request_recheck(int sig)
{
    (void)sig;
    recheck_requested = 1;
}

static long uptime(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now))
        exit(1);
    return now.tv_sec;
}

static bool equals(const char *file, const char *expected)
{
    FILE *in = fopen(file, "r");
    if (!in)
        return false;
    char line[80];
    bool ok = fgets(line, sizeof line, in) && !strcmp(line, expected);
    fclose(in);
    return ok;
}

static int bit(const char *path)
{
    if (equals(path, "1\n")) return 1;
    if (equals(path, "0\n")) return 0;
    return UNKNOWN;
}

static int command(void)
{
    if (equals(CMD, "0 0\n")) return ALLOW;
    if (equals(CMD, "0 1\n")) return PAUSE;
    return UNKNOWN;
}

static bool within(const char *file, long min, long max)
{
    FILE *in = fopen(file, "r");
    if (!in)
        return false;
    char line[64], *end;
    bool ok = fgets(line, sizeof line, in) != NULL;
    fclose(in);
    if (!ok)
        return false;
    long value = strtol(line, &end, 10);
    return end != line && !strcmp(end, "\n") && value >= min && value <= max;
}

static bool thermal_clear(void)
{
    if (!equals(ZONE "type", "mtktsbattery\n") || !equals(ZONE "mode", "enabled\n") ||
        !within(ZONE "temp", 15000, 37999) || !within(BAT "temp", 150, 379) ||
        !equals(ZONE "cdev0/cur_state", "0\n") || !equals(ZONE "cdev1/cur_state", "0\n") ||
        !equals(ZONE "cdev2/cur_state", "0\n"))
        return false;
    FILE *in = fopen(ROOT "/proc/driver/thermal/clbcct", "r");
    if (!in)
        return false;
    char line[128];
    bool clear = false;
    while (fgets(line, sizeof line, in))
        if (!strcmp(line, "curr_limit 65535\n"))
            clear = true;
    fclose(in);
    return clear;
}

static bool healthy(void)
{
    return bit(BAT "present") == 1 && equals(BAT "health", "Good\n") &&
           within(BAT "voltage_now", 3300000, 4450000) &&
           bit(MTK "en_safety_timer") == 1 && bit(MTK "en_power_path") == 1 &&
           thermal_clear();
}

static double gauge(long now, long *stamp)
{
    FILE *in = fopen(RUN "gauge.history", "r");
    if (!in)
        return -1;
    char line[512];
    bool ok = fgets(line, sizeof line, in) && strchr(line, '\n');
    fclose(in);
    if (!ok || strncmp(line, "t=", 2))
        return -1;
    char *end;
    long t = strtol(line + 2, &end, 10);
    if (end == line + 2 || *end != ' ' || t < 0 || t > now || now - t > 10)
        return -1;
    const char key[] = " estimated_percent=";
    char *start = strstr(line, key);
    if (!start)
        return -1;
    start += strlen(key);
    double soc = strtod(start, &end);
    if (end == start || !isfinite(soc) || soc < 0 || soc > 100 ||
        strncmp(end, " assumed_mAh=", 13))
        return -1;
    char *capacity = end + 13;
    long mah = strtol(capacity, &end, 10);
    if (mah <= 0 || mah > 20000 || strcmp(end, "\n"))
        return -1;
    *stamp = t;
    return soc;
}

static int decide(struct policy *p, long now, int usb, int cmd, double soc,
                  long stamp, bool safe, const char **reason)
{
    if (usb != p->last_usb) {
        p->connected = now;
        p->first_sample = -1;
        p->last_usb = usb;
    }
    if (usb == 0) {
        *reason = "unplugged";
        return UNKNOWN;
    }
    if (cmd == UNKNOWN) {
        *reason = "unknown-command";
        return UNKNOWN;
    }
    if (p->demand == UNKNOWN)
        p->demand = cmd;
    if (usb != 1 || !safe || soc < 0) {
        p->first_sample = -1;
        *reason = usb != 1 ? "usb-unknown" : !safe ? "safety-hold" : "gauge-invalid";
        return PAUSE;
    }
    if (stamp > p->connected && p->first_sample < 0)
        p->first_sample = stamp;
    if (p->first_sample < 0 || stamp <= p->first_sample) {
        *reason = "waiting-for-fresh-samples";
        return PAUSE;
    }
    if (soc > 70) p->demand = PAUSE;
    if (soc < 50) p->demand = ALLOW;
    *reason = soc > 70 ? "above-70" : soc < 50 ? "below-50" : "hold-band";
    return p->demand;
}

static bool change(int target)
{
    FILE *out = fopen(CMD, "w");
    if (!out)
        return false;
    int written = fprintf(out, "0 %d\n", target);
    int closed = fclose(out);
    return written == 4 && !closed && command() == target;
}

static void record(long now, int usb, double soc, int cmd, const struct policy *p,
                   const char *reason)
{
    static char events[16][180];
    static int next;
    static char previous[128];
    char state[128];
    snprintf(state, sizeof state, "usb=%d disabled=%d owned=%d demand=%d reason=%s",
             usb, cmd, p->owned, p->demand, reason);
    if (strcmp(previous, state)) {
        strcpy(previous, state);
        snprintf(events[next], sizeof events[next], "t=%ld soc=%.2f %s\n", now, soc, state);
        next = (next + 1) % 16;
    }
    char path[] = RUN "charge.XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0)
        return;
    FILE *out = fdopen(fd, "w");
    if (!out) {
        close(fd);
        unlink(path);
        return;
    }
    fprintf(out, "now=%ld soc=%.2f %s\n", now, soc, state);
    for (int i = 15; i >= 0; i--)
        fputs(events[(next + i) % 16], out);
    int failed = ferror(out);
    if (fclose(out) || failed || rename(path, RUN "charge.status"))
        unlink(path);
}

static void step(struct policy *p)
{
    long now = uptime(), stamp = -1;
    int usb = bit(POWER "usb/online"), cmd = command();
    double soc = gauge(now, &stamp);
    const char *reason;
    int target = decide(p, now, usb, cmd, soc, stamp, healthy(), &reason);
    if (target == ALLOW && cmd == PAUSE && !p->owned) {
        reason = "external-pause";
    } else if (target != UNKNOWN && target != cmd) {
        if (target == ALLOW && (!healthy() || bit(POWER "usb/online") != 1 ||
                                !within(BAT "voltage_now", 3300000, 4200000))) {
            reason = "resume-interlock";
        } else if (command() != cmd || !change(target)) {
            reason = "write-or-readback-error";
        } else {
            p->owned = target == PAUSE;
        }
        cmd = command();
    }
    record(now, usb, soc, cmd, p, reason);
}

static void recheck(struct policy *p)
{
    // Keep continuity only inside this process and while the same observed
    // USB session still has the pause we issued. Never restore from disk.
    if (p->last_usb != 1 || bit(POWER "usb/online") != 1 || command() != PAUSE)
        p->owned = false;
    p->connected = uptime();
    p->first_sample = -1;
}

int main(int argc, char **argv)
{
    if (argc != 2 || strcmp(argv[1], "run")) {
        fputs("usage: charge run\n", stderr);
        return 1;
    }
    int fd = open(RUN "charge.lock", O_CREAT | O_WRONLY | O_NOFOLLOW, 0600);
    if (fd < 0 || flock(fd, LOCK_EX | LOCK_NB)) {
        perror("charge lock");
        return 1;
    }
    struct sigaction hup = {.sa_handler = request_recheck, .sa_flags = SA_RESTART};
    if (sigemptyset(&hup.sa_mask) || sigaction(SIGHUP, &hup, NULL)) {
        perror("charge recheck handler");
        return 1;
    }
    struct policy p = {.demand = UNKNOWN, .last_usb = UNKNOWN, .first_sample = -1};
    for (;;) {
        if (recheck_requested) {
            recheck_requested = 0;
            recheck(&p);
        }
        step(&p);
        sleep(1);
    }
}
