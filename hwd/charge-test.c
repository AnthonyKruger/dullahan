// Run only against isolated fixture files, with the same policy and I/O as charge.
#define ROOT "./mock"
#define main charge_entry
#include "charge.c"
#undef main
#undef NDEBUG
#include <assert.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/stat.h>

static void put(const char *file, const char *text)
{
    char path[256];
    strcpy(path, file);
    for (char *p = path; *p; p++) {
        if (*p == '/') {
            *p = 0;
            assert(mkdir(path, 0700) == 0 || errno == EEXIST);
            *p = '/';
        }
    }
    FILE *out = fopen(file, "w");
    assert(out && fprintf(out, "%s\n", text) > 0 && !fclose(out));
}

static void input(const char *soc, int age)
{
    char sample[180];
    snprintf(sample, sizeof sample, "t=%ld uA=0 estimated_percent=%s assumed_mAh=2946",
             uptime() - age, soc);
    put(RUN "gauge.next", sample);
    assert(rename(RUN "gauge.next", RUN "gauge.history") == 0);
}

static void check(struct policy *p, const char *soc, int expected)
{
    input(soc, 0);
    step(p);
    assert(command() == expected);
}

static char *test_program;

static pid_t controller(const char *initial)
{
    input(initial, 0);
    pid_t pid = fork();
    assert(pid >= 0);
    if (!pid) {
        execl(test_program, test_program, "--controller", (char *)NULL);
        _exit(127);
    }
    return pid;
}

static void stop(pid_t pid)
{
    int status;
    assert(kill(pid, SIGTERM) == 0);
    assert(waitpid(pid, &status, 0) == pid && WIFSIGNALED(status));
}

static bool status_has(const char *fields)
{
    FILE *file = fopen(RUN "charge.status", "r");
    if (!file)
        return false;
    char line[256];
    bool matches = fgets(line, sizeof line, file) && strstr(line, fields);
    fclose(file);
    return matches;
}

static bool wait_for(const char *soc, const char *fields)
{
    for (int i = 0; i < 50; i++) {
        input(soc, 0);
        if (status_has(fields))
            return true;
        usleep(100000);
    }
    return false;
}

static void restart_fixture(void)
{
    put(CMD, "0 0");
    assert(unlink(RUN "charge.status") == 0);
    pid_t pid = controller("75");
    bool acquired = wait_for("75", "disabled=1 owned=1");
    stop(pid);
    assert(acquired && command() == PAUSE);

    pid = controller("40");
    bool external = wait_for("40", "owned=0 demand=0 reason=external-pause");
    input("40", 0);
    sleep(2);
    external = external && status_has("disabled=1 owned=0 demand=0 reason=external-pause");
    stop(pid);
    assert(external && command() == PAUSE);
    puts("PASS fresh process treats an inherited pause as external");
}

static void recheck_fixture(void)
{
    put(CMD, "0 0");
    assert(unlink(RUN "charge.status") == 0);
    pid_t pid = controller("75");
    assert(wait_for("75", "disabled=1 owned=1 demand=1 reason=above-70"));

    // Keep the existing sample fixed. Recheck must wait instead of using it.
    assert(kill(pid, SIGHUP) == 0);
    for (int i = 0; i < 30 && !status_has("reason=waiting-for-fresh-samples"); i++)
        usleep(100000);
    assert(status_has("disabled=1 owned=1 demand=1 reason=waiting-for-fresh-samples"));

    put(BAT "temp", "400");
    assert(wait_for("40", "disabled=1 owned=1 demand=1 reason=safety-hold"));
    put(BAT "temp", "300");
    put(BAT "voltage_now", "4350000");
    assert(wait_for("40", "disabled=1 owned=1 demand=0 reason=resume-interlock"));
    put(BAT "voltage_now", "3800000");
    assert(wait_for("40", "disabled=0 owned=0 demand=0 reason=below-50"));
    stop(pid);

    put(CMD, "0 1");
    assert(unlink(RUN "charge.status") == 0);
    pid = controller("40");
    assert(wait_for("40", "disabled=1 owned=0 demand=0 reason=external-pause"));
    assert(kill(pid, SIGHUP) == 0);
    for (int i = 0; i < 30 && !status_has("reason=waiting-for-fresh-samples"); i++)
        usleep(100000);
    assert(status_has("disabled=1 owned=0 demand=0 reason=waiting-for-fresh-samples"));
    bool external = wait_for("40", "disabled=1 owned=0 demand=0 reason=external-pause");
    stop(pid);
    assert(external && command() == PAUSE);
    puts("PASS live recheck keeps fresh-sample, voltage and external pause checks");
}

static void ownership_loss_fixture(void)
{
    const struct {
        const char *path, *value, *status;
    } cases[] = {
        {POWER "usb/online", "0", "disabled=1 owned=0 demand=1 reason=unplugged"},
        {CMD, "0 2", "disabled=-1 owned=0 demand=1 reason=unknown-command"},
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        put(POWER "usb/online", "1");
        put(CMD, "0 0");
        assert(unlink(RUN "charge.status") == 0);
        pid_t pid = controller("75");
        assert(wait_for("75", "disabled=1 owned=1 demand=1 reason=above-70"));
        put(cases[i].path, cases[i].value);
        assert(kill(pid, SIGHUP) == 0);
        bool dropped = wait_for("75", cases[i].status);
        stop(pid);
        assert(dropped);
    }
    puts("PASS recheck drops ownership on unplug or unknown command");
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--controller")) {
        char *args[] = {"charge", "run", NULL};
        return charge_entry(2, args);
    }
    assert(argc == 1);
    test_program = realpath(argv[0], NULL);
    assert(test_program);
    char dir[] = "./charge-test-XXXXXX";
    assert(mkdtemp(dir) && !chdir(dir));
    put(CMD, "0 0");
    put(POWER "usb/online", "1");
    put(BAT "health", "Good");
    put(BAT "present", "1");
    put(BAT "voltage_now", "3800000");
    put(BAT "temp", "300");
    put(ZONE "type", "mtktsbattery");
    put(ZONE "mode", "enabled");
    put(ZONE "temp", "30000");
    put(ZONE "cdev0/cur_state", "0");
    put(ZONE "cdev1/cur_state", "0");
    put(ZONE "cdev2/cur_state", "0");
    put(ROOT "/proc/driver/thermal/clbcct", "curr_limit 65535");
    put(MTK "en_safety_timer", "1");
    put(MTK "en_power_path", "1");
    struct policy p = {.last_usb = UNKNOWN, .demand = UNKNOWN};
    check(&p, "49", PAUSE);
    p.connected = uptime() - 10;
    input("49", 5);
    step(&p);
    assert(command() == PAUSE);
    check(&p, "49", ALLOW);
    check(&p, "50", ALLOW);
    check(&p, "70", ALLOW);
    check(&p, "70.01", PAUSE);
    check(&p, "70", PAUSE);
    check(&p, "50", PAUSE);
    check(&p, "49.99", ALLOW);
    puts("PASS thresholds and hysteresis");
    const char *invalid[] = {"unknown", "nan", "-1", "101", "12x"};
    for (int i = 0; i < 5; i++) {
        check(&p, invalid[i], PAUSE);
        input("45", 5);
        step(&p);
        check(&p, "45", ALLOW);
    }
    input("40", 11);
    step(&p);
    assert(command() == PAUSE);
    assert(!unlink(RUN "gauge.history"));
    step(&p);
    assert(command() == PAUSE);
    puts("PASS malformed, missing, stale and invalid gauge");
    put(POWER "usb/online", "0");
    put(CMD, "0 0");
    check(&p, "95", ALLOW);
    put(POWER "usb/online", "1");
    check(&p, "45", PAUSE);
    p.connected = uptime() - 10;
    input("45", 5);
    step(&p);
    assert(command() == PAUSE);
    check(&p, "45", ALLOW);
    puts("PASS reconnect and two-sample gate");
    put(BAT "temp", "400");
    check(&p, "40", PAUSE);
    put(BAT "temp", "300");
    input("40", 5);
    step(&p);
    put(BAT "voltage_now", "4350000");
    check(&p, "40", PAUSE);
    put(BAT "voltage_now", "3800000");
    check(&p, "40", ALLOW);
    put(CMD, "0 1");
    check(&p, "40", PAUSE);
    assert(!p.owned);
    puts("PASS thermal, voltage and external pause interlocks");
    restart_fixture();
    recheck_fixture();
    ownership_loss_fixture();
    free(test_program);
    return 0;
}
