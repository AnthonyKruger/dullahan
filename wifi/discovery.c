// Authenticated LAN rendezvous for the paired Head. No addresses from
// request text are passed to the policy manager. Only recvfrom's peer is.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define NS "dullahan-discovery-v09"
#ifdef DISCOVERY_TEST
#define KEYGEN "/usr/bin/ssh-keygen", "ssh-keygen"
#define HOST "host"
#define MANAGER "./network"
#else
#define LAB "/run/ssh-lab"
#define KEYGEN LAB "/ld-linux-aarch64.so.1", "ld", "--library-path", LAB, LAB "/ssh-keygen"
#define HOST "/srv/.identity/host"
#define MANAGER "/bin/network"
#endif

enum { PORT = 42222, MAX = 768 };
static const char *local, *head, *body, *generation;

static int64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) exit(1);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

static void nonce(char out[65]) {
    unsigned char bytes[32];
    if (getrandom(bytes, sizeof bytes, 0) != sizeof bytes) exit(1);
    for (int i = 0; i < 32; ++i) sprintf(out + i*2, "%02x", bytes[i]);
}

static int done(pid_t pid) {
    int status;
    return pid > 0 && waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status);
}

// Per-instance root-only RAM directory. OpenSSH performs all signing and
// verification. Both public keys are implicit in each signed transcript.
static int signature(const char *line, const char *sig, size_t size) {
    FILE *f = fopen("message", "w");
    if (!f) return 0;
    int ok = fprintf(f, "%s%s %s\n", line, head, body) > 0;
    if (fclose(f) || !ok) return 0;
    if (sig) {
        f = fopen("signature", "w");
        if (!f) return 0;
        ok = fwrite(sig, 1, size, f) == size;
        if (fclose(f) || !ok) return 0;
    }
    pid_t pid = fork();
    if (!pid) {
        alarm(3);
        if (!freopen("message", "r", stdin) ||
            !freopen(sig ? "/dev/null" : "signature", "w", stdout)) _exit(1);
        if (sig) execl(KEYGEN, "-Y", "verify", "-n", NS, "-f", "allowed", "-I", "head",
                       "-s", "signature", (char *)NULL);
        else execl(KEYGEN, "-q", "-Y", "sign", "-n", NS, "-f", HOST, (char *)NULL);
        _exit(1);
    }
    return done(pid);
}

static int apply(const char *peer) {
    pid_t pid = fork();
    if (!pid) {
        alarm(12);
        execl(MANAGER, "network", "relocate", peer, local, generation, (char *)NULL);
        _exit(1);
    }
    return done(pid);
}

static int on_link(int fd, struct in_addr addr) {
#ifdef DISCOVERY_TEST
    (void)fd;
    return (ntohl(addr.s_addr) >> 24) == 127;
#else
    struct ifreq req = {.ifr_name = "wlan0"};
    if (ioctl(fd, SIOCGIFADDR, &req)) return 0;
    uint32_t own = ((struct sockaddr_in *)&req.ifr_addr)->sin_addr.s_addr;
    if (own != inet_addr(local) || ioctl(fd, SIOCGIFNETMASK, &req)) return 0;
    uint32_t mask = ((struct sockaddr_in *)&req.ifr_netmask)->sin_addr.s_addr;
    uint32_t ip = addr.s_addr, n = ntohl(ip);
    if (!(n >> 24 == 10 || n >> 20 == 0xac1 || n >> 16 == 0xc0a8)) return 0;
    return mask && ((ip ^ own) & mask) == 0 && (ip & ~mask) && (ip | mask) != UINT32_MAX;
#endif
}

int main(int argc, char **argv) {
    if (argc != 5) return 1;
    local = argv[1]; head = argv[2]; body = argv[3]; generation = argv[4];
    struct in_addr me;
    if (!inet_aton(local, &me) || strlen(local) >= INET_ADDRSTRLEN ||
        strlen(head) != 68 || strlen(body) != 68) return 1;
    umask(077);
    FILE *allowed = fopen("allowed", "w");
    if (!allowed || fprintf(allowed, "head ssh-ed25519 %s\n", head) < 0 || fclose(allowed)) return 1;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return 1;
    struct sockaddr_in bindto = {.sin_family=AF_INET, .sin_port=htons(PORT)};
#ifdef DISCOVERY_TEST
    bindto.sin_addr = me;
#else
    if (setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof "wlan0")) return 1;
#endif
    if (bind(fd, (void *)&bindto, sizeof bindto)) return 1;
    FILE *ready = fopen("pid", "w");
    if (!ready || fprintf(ready, "%d\n", getpid()) < 0 || fclose(ready)) return 1;

    struct sockaddr_in pending = {0};
    int64_t expires = 0, next = 0;
    char challenge[65] = "", request[65] = "";
    for (;;) {
        char packet[MAX+1], line[224], peer[INET_ADDRSTRLEN];
        struct sockaddr_in src;
        socklen_t sl = sizeof src;
        ssize_t n = recvfrom(fd, packet, sizeof packet, 0, (void *)&src, &sl);
        if (n < 0) { if (errno == EINTR) continue; return 1; }
        if (n > MAX || n < 90 || memchr(packet, 0, n) ||
            src.sin_addr.s_addr == me.s_addr || ntohs(src.sin_port) < 1024 ||
            !inet_ntop(AF_INET, &src.sin_addr, peer, sizeof peer)) continue;
        packet[n] = 0;
        char *sig = strchr(packet, '\n');
        if (!sig || strncmp(++sig, "-----BEGIN SSH SIGNATURE-----\n", 30)) continue;
        int64_t t = now();
        int find = !strncmp(packet, "D9 FIND ", 8);
        char fresh[65];
        if (find) {
            size_t off = 8 + strlen(peer) + 1;
            if (off+64 >= (size_t)n || strspn(packet+off, "0123456789abcdef") != 64) continue;
            memcpy(fresh, packet+off, 64); fresh[64] = 0;
            snprintf(line, sizeof line, "D9 FIND %s %s - -\n", peer, fresh);
        } else {
            if (t >= expires || src.sin_addr.s_addr != pending.sin_addr.s_addr ||
                src.sin_port != pending.sin_port) continue;
            snprintf(line, sizeof line, "D9 MOVE %s %s %s %s\n", peer, request, local, challenge);
        }
        if (strlen(line) != (size_t)(sig-packet) || memcmp(line, packet, strlen(line)) ||
            !on_link(fd, src.sin_addr)) continue;
        // Limit expensive OpenSSH work even for inputs with valid framing.
        if (find && t < next) continue;
        if (find) next = t + 200;
        else expires = 0; // A matching challenge is single use, even on failure.
        if (!signature(line, sig, n-(sig-packet))) continue;
        if (find) {
            pending = src;
            strcpy(request, fresh);
            nonce(challenge);
            expires = now()+10000;
        } else if (!apply(peer)) continue;
        snprintf(line, sizeof line, "D9 %s %s %s %s %s\n", find ? "OFFER" : "READY",
                 peer, request, local, challenge);
        if (!signature(line, NULL, 0)) continue;
        FILE *s = fopen("signature", "r");
        if (!s) continue;
        size_t len = strlen(line);
        memcpy(packet, line, len);
        size_t bytes = fread(packet+len, 1, MAX-len, s);
        fclose(s);
        if (bytes && len+bytes < MAX)
            sendto(fd, packet, len+bytes, 0, (void *)&src, sizeof src);
    }
}
