#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define HISTORY "/run/hwd.history"
#define LOCK "/run/hwd.pid"
enum { INTERVAL = 5, COUNT = 12, SAMPLE_SIZE = 2048 };

static long uptime(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now) < 0) {
        perror("clock_gettime");
        exit(1);
    }
    return now.tv_sec;
}

static int read_value(int dir, const char *name, char *value, size_t size)
{
    int fd = openat(dir, name, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t len = read(fd, value, size - 1);
    close(fd);
    if (len <= 0 || len == (ssize_t)size - 1)
        return 0;
    value[len] = 0;
    value[strcspn(value, "\r\n")] = 0;
    return value[0] != 0;
}

enum kind { TEXT, NUMBER, TEMP, PERCENT };

static void field(FILE *out, int dir, const char *file, const char *label, enum kind kind)
{
    char raw[80];
    fprintf(out, " %s=", label);
    if (!read_value(dir, file, raw, sizeof raw)) {
        fputs("unavailable", out);
        return;
    }
    if (kind != TEXT) {
        char *end;
        errno = 0;
        long value = strtol(raw, &end, 10);
        if (errno || *end || (kind == PERCENT && (value < 0 || value > 100)) ||
            (kind == TEMP && (value == -127000 || value == -1000))) {
            fprintf(out, "invalid(%s)", raw);
            return;
        }
    }
    fputs(raw, out);
}

static void cooling(FILE *out, DIR *zone)
{
    struct dirent *entry;
    while ((entry = readdir(zone))) {
        const char *name = entry->d_name;
        if (strncmp(name, "cdev", 4) || !name[4] || name[4 + strspn(name + 4, "0123456789")])
            continue;
        int dev = openat(dirfd(zone), name, O_RDONLY | O_DIRECTORY);
        char type[80];
        int identified = read_value(dev, "type", type, sizeof type);
        field(out, dev, "cur_state", identified ? type : name, NUMBER);
        if (dev >= 0)
            close(dev);
    }
}

static void sample(FILE *out)
{
    static const char *types[] = {"mtktscpu", "mtktsbattery", "mtktscharger",
                                  "mtktscharger2", "mtktspmic", "mtktsAP"};
    enum { ZONES = sizeof types / sizeof types[0] };
    int found[ZONES] = {0};
    fprintf(out, "uptime_s=%ld\n", uptime());
    DIR *zones = opendir("/sys/class/thermal");
    struct dirent *entry;
    while (zones && (entry = readdir(zones))) {
        if (strncmp(entry->d_name, "thermal_zone", 12))
            continue;
        int fd = openat(dirfd(zones), entry->d_name, O_RDONLY | O_DIRECTORY);
        if (fd < 0)
            continue;
        char type[80];
        if (read_value(fd, "type", type, sizeof type)) {
            for (int i = 0; i < ZONES; i++) {
                if (strcmp(type, types[i]))
                    continue;
                found[i] = 1;
                fputs(type, out);
                field(out, fd, "temp", "mC", TEMP);
                field(out, fd, "mode", "mode", TEXT);
                DIR *zone = fdopendir(fd);
                if (zone) {
                    cooling(out, zone);
                    closedir(zone);
                    fd = -1;
                } else {
                    fputs(" cooling=unavailable", out);
                }
                fputc('\n', out);
                break;
            }
        }
        if (fd >= 0)
            close(fd);
    }
    if (zones)
        closedir(zones);
    for (int i = 0; i < ZONES; i++)
        if (!found[i])
            fprintf(out, "%s unavailable\n", types[i]);

    int bat = open("/sys/class/power_supply/battery", O_RDONLY | O_DIRECTORY);
    fputs("battery", out);
    field(out, bat, "temp", "tenths_C", NUMBER);
    field(out, bat, "voltage_now", "uV", NUMBER);
    field(out, bat, "current_now", "uA", NUMBER);
    field(out, bat, "capacity", "percent", PERCENT);
    field(out, bat, "status", "status", TEXT);
    field(out, bat, "health", "health", TEXT);
    fputc('\n', out);
    if (bat >= 0)
        close(bat);
}

static int status(void)
{
    FILE *in = fopen(HISTORY, "r");
    if (!in) {
        perror(HISTORY);
        return 1;
    }
    char line[512];
    long timestamp;
    if (!fgets(line, sizeof line, in) || sscanf(line, "uptime_s=%ld", &timestamp) != 1) {
        fclose(in);
        return 1;
    }
    long age = uptime() - timestamp;
    int stale = age < 0 || age > INTERVAL * 2;
    printf("sample=%s age_s=%ld\n%s", stale ? "stale" : "recent", age, line);
    while (fgets(line, sizeof line, in) && strncmp(line, "uptime_s=", 9))
        fputs(line, stdout);
    fclose(in);
    return stale ? 2 : 0;
}

static int monitor(void)
{
    static char history[COUNT][SAMPLE_SIZE];
    umask(077);
    int lock = open(LOCK, O_CREAT | O_WRONLY | O_NOFOLLOW, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB) || ftruncate(lock, 0) ||
        dprintf(lock, "%ld\n", (long)getpid()) < 0) {
        perror(LOCK);
        return 1;
    }
    for (int slot = 0; ; slot = (slot + 1) % COUNT) {
        FILE *buf = fmemopen(history[slot], SAMPLE_SIZE, "w");
        if (!buf)
            return 1;
        sample(buf);
        long length = ftell(buf);
        if (fclose(buf) || length < 0 || length >= SAMPLE_SIZE)
            return 1;
        char tmp[] = HISTORY ".XXXXXX";
        int fd = mkstemp(tmp);
        if (fd < 0)
            return 1;
        FILE *out = fdopen(fd, "w");
        if (!out) {
            close(fd);
            unlink(tmp);
            return 1;
        }
        for (int i = 0; i < COUNT; i++)
            fputs(history[(slot + COUNT - i) % COUNT], out);
        int failed = ferror(out);
        if (fclose(out) || failed || rename(tmp, HISTORY)) {
            unlink(tmp);
            return 1;
        }
        sleep(INTERVAL);
    }
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "run"))
        return monitor();
    if (argc == 2 && !strcmp(argv[1], "status"))
        return status();
    if (argc == 2 && !strcmp(argv[1], "once")) {
        sample(stdout);
        return 0;
    }
    fputs("usage: hwd run|status|once\n", stderr);
    return 1;
}
