// RH3 CPU guard. The kernel retains all thermal trips and charger controls.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

enum { CAP = 1248000, MIN_CAP = 793000 };
static volatile sig_atomic_t stopping;

struct cluster {
    const char *path;
    int original;
    int applied;
};

static struct cluster clusters[] = {
    {"/sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq", 0, 0},
    {"/sys/devices/system/cpu/cpufreq/policy4/scaling_max_freq", 0, 0},
};

static void stop(int sig)
{
    (void)sig;
    stopping = 1;
}

static int frequency(const char *path)
{
    FILE *file = fopen(path, "r");
    if (!file)
        return -1;
    int value;
    int ok = fscanf(file, "%d", &value);
    fclose(file);
    return ok == 1 ? value : -1;
}

// Only undo a cap that we applied and that is still in effect.
static bool limit(struct cluster *c, int requested)
{
    int current = frequency(c->path);
    if (current < 0)
        return false;
    if (c->applied && current != c->applied)
        c->applied = 0;
    if (!c->applied) {
        if (!requested || current <= requested)
            return true;
        c->original = current;
    }
    int target = requested && requested < c->original ? requested : c->original;
    if (current != target) {
        FILE *file = fopen(c->path, "w");
        if (!file)
            return false;
        int result = fprintf(file, "%d\n", target);
        int closed = fclose(file);
        if (result < 0 || closed)
            return false;
        c->applied = target == c->original ? 0 : target;
        if (frequency(c->path) != target)
            return false;
    }
    return true;
}

struct readings {
    long seconds;
    int cpu, battery, pack;
};

static struct readings latest(void)
{
    struct readings r = {-1, -1, -1, -1};
    FILE *file = fopen("/run/hwd.history", "r");
    if (!file)
        return r;
    char line[512];
    if (fgets(line, sizeof line, file) && sscanf(line, "uptime_s=%ld", &r.seconds) == 1) {
        while (fgets(line, sizeof line, file) && strncmp(line, "uptime_s=", 9)) {
            if (sscanf(line, "mtktscpu mC=%d", &r.cpu) == 1 ||
                sscanf(line, "mtktsbattery mC=%d", &r.battery) == 1)
                continue;
            sscanf(line, "battery tenths_C=%d", &r.pack);
        }
    }
    fclose(file);
    return r;
}

static long uptime(void)
{
    struct timespec now;
    return clock_gettime(CLOCK_BOOTTIME, &now) ? -1 : now.tv_sec;
}

static int decide(struct readings r, long now, int previous)
{
    if (r.seconds < 0 || now < r.seconds || now - r.seconds > 10 ||
        r.cpu < 0 || r.battery < 0 || r.pack < 0)
        return MIN_CAP;
    if (r.cpu >= 65000 || r.battery >= 43000 || r.pack >= 430)
        return MIN_CAP;
    if (previous == MIN_CAP && (r.cpu > 60000 || r.battery > 40000 || r.pack > 400))
        return MIN_CAP;
    if (r.cpu >= 60000 || r.battery >= 40000 || r.pack >= 400)
        return CAP;
    if (previous && (r.cpu > 55000 || r.battery > 38000 || r.pack > 380))
        return CAP;
    return 0;
}

static bool apply(int target)
{
    bool ok = true;
    for (size_t i = 0; i < sizeof clusters / sizeof clusters[0]; i++)
        if (!limit(&clusters[i], target))
            ok = false;
    return ok;
}

static int test(void)
{
    // Inject only into this process. No fake values enter the kernel or hwd.
    const struct { int cpu, pack, age, expected; } cases[] = {
        {61000, 320, 0, CAP}, {57000, 320, 0, CAP}, {53000, 320, 0, 0},
        {33000, 410, 0, CAP}, {33000, 435, 0, MIN_CAP}, {33000, 320, 0, 0},
        {33000, 320, 11, MIN_CAP}, {-1, 320, 0, MIN_CAP}, {33000, 320, 0, 0}
    };
    int target = 0;
    for (size_t i = 0; i < sizeof cases / sizeof cases[0] && !stopping; i++) {
        if (decide(latest(), uptime(), 0))
            return 1;
        struct readings r = {100 - cases[i].age, cases[i].cpu, 32000, cases[i].pack};
        target = decide(r, 100, target);
        if (target != cases[i].expected || !apply(target))
            return 1;
        printf("case %zu target=%d readback=%d,%d\n", i, target,
               frequency(clusters[0].path), frequency(clusters[1].path));
    }
    return stopping ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "run") && strcmp(argv[1], "test"))) {
        fputs("usage: thermal run|test\n", stderr);
        return 1;
    }
    int lock = open("/run/thermal.lock", O_WRONLY | O_CREAT | O_NOFOLLOW, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) {
        perror("thermal lock");
        return 1;
    }
    signal(SIGTERM, stop);
    signal(SIGINT, stop);
    signal(SIGHUP, stop);
    signal(SIGPIPE, SIG_IGN);
    int result = 0;
    if (!strcmp(argv[1], "test")) {
        result = test();
    } else {
        int target = 0;
        while (!stopping) {
            target = decide(latest(), uptime(), target);
            if (!apply(target))
                perror("CPU policy readback failed");
            sleep(2);
        }
    }
    if (!apply(0))
        return 1;
    return result;
}
