// Paired USB kits only. Parse the entire fixed wire layout before creating files.
// Never give an archive-supplied path, mode, owner or link to the filesystem.
#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { INSTALL = 1, UPDATE = 2, ADOPT = 4, ALL = 7, BLOCK = 512 };
struct entry {
    const char *name;
    unsigned actions, limit;
    off_t offset;
    unsigned size;
};
static struct entry entries[] = {
    {"debian.tar", INSTALL, 512U << 20, 0, 0},
    {"digest", INSTALL, 64, 0, 0},
    {"kit/", ALL, 0, 0, 0},
    {"kit/admin.pub", ALL, 16384, 0, 0},
    {"kit/console.initial", INSTALL, 16384, 0, 0},
    {"kit/enter", ALL, 1U << 20, 0, 0},
    {"kit/head.pub", INSTALL | ADOPT, 16384, 0, 0},
    {"kit/host", INSTALL | ADOPT, 16384, 0, 0},
    {"kit/host.pub", INSTALL | ADOPT, 16384, 0, 0},
    {"kit/manager", ALL, 12U << 20, 0, 0},
};
#define COUNT (sizeof entries / sizeof entries[0])

static void require(int ok) {
    if (!ok) {
        fputs("Invalid or unreadable server bundle\n", stderr);
        exit(1);
    }
}

static void zeros(int fd, off_t start, off_t end) {
    unsigned char buf[BLOCK];
    while (start < end) {
        ssize_t n = end - start > BLOCK ? BLOCK : end - start;
        require(pread(fd, buf, n, start) == n);
        for (ssize_t i = 0; i < n; ++i)
            require(buf[i] == 0);
        start += n;
    }
}

// Reconstruct the canonical header. This also excludes tar extensions,
// prefixes, sparse records, nonzero owners, hidden names and extra metadata.
static unsigned header(int fd, off_t pos, const struct entry *e) {
    unsigned char raw[BLOCK];
    char want[BLOCK] = {0};
    require(pread(fd, raw, BLOCK, pos) == BLOCK);
    uint64_t size = 0;
    for (int i = 124; i < 135; ++i) {
        require(raw[i] >= '0' && raw[i] <= '7');
        size = size * 8 + raw[i] - '0';
    }
    require(size <= e->limit && (size != 0) == (e->limit != 0));
    if (!strcmp(e->name, "digest"))
        require(size == 64);
    memcpy(want, e->name, strlen(e->name));
    snprintf(want + 100, 8, "%07o", e->limit ? 0600 : 0700);
    memset(want + 108, '0', 7); // uid
    memset(want + 116, '0', 7); // gid
    snprintf(want + 124, 12, "%011o", (unsigned)size);
    memcpy(want + 136, "00000000000", 11);
    memset(want + 148, ' ', 8);
    want[156] = e->limit ? '0' : '5';
    memcpy(want + 257, "ustar", 5);
    memcpy(want + 263, "00", 2);
    unsigned sum = 0;
    for (int i = 0; i < BLOCK; ++i)
        sum += (unsigned char)want[i];
    snprintf(want + 148, 7, "%06o", sum);
    require(!memcmp(want, raw, BLOCK));
    return (unsigned)size;
}

int main(int argc, char **argv) {
    require(argc == 3);
    unsigned action = !strcmp(argv[1], "server-install")  ? INSTALL
                      : !strcmp(argv[1], "server-update") ? UPDATE
                      : !strcmp(argv[1], "server-adopt")  ? ADOPT
                                                          : 0;
    require(action && chdir(argv[2]) == 0);
    int fd = open("bundle", O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    struct stat st;
    require(fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode));
    require(st.st_size > 0 && st.st_size % 65536 == 0 &&
            st.st_size <= (action == INSTALL ? 512 : 32) * 1024 * 1024);
    off_t pos = 0;
    for (size_t i = 0; i < COUNT; ++i) {
        struct entry *e = &entries[i];
        if (!(e->actions & action))
            continue;
        e->size = header(fd, pos, e);
        e->offset = pos + BLOCK;
        off_t end = e->offset + e->size;
        pos = (end + BLOCK - 1) / BLOCK * BLOCK;
        require(pos <= st.st_size);
        zeros(fd, end, pos);
        if (!strcmp(e->name, "digest")) {
            char hex[65] = {0};
            require(pread(fd, hex, 64, e->offset) == 64);
            require(strspn(hex, "0123456789abcdef") == 64);
        }
        if (!strcmp(e->name, "kit/console.initial")) {
            static const char disabled[] = "{\"Pending\":true}";
            char text[sizeof disabled - 1];
            require(e->size == sizeof text);
            require(pread(fd, text, sizeof text, e->offset) == (ssize_t)sizeof text);
            require(!memcmp(text, disabled, sizeof text));
        }
    }
    // Python tarfile adds two terminators, rounds to 10 KiB then USB to 64 KiB.
    off_t padded = (pos + 2 * BLOCK + 10239) / 10240 * 10240;
    require(st.st_size == (padded + 65535) / 65536 * 65536);
    zeros(fd, pos, st.st_size);

    umask(077);
    require(mkdir("kit", 0700) == 0);
    unsigned char buf[65536];
    for (size_t i = 0; i < COUNT; ++i) {
        struct entry *e = &entries[i];
        if (!e->size)
            continue;
        int out = open(e->name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
        require(out >= 0);
        for (unsigned done = 0; done < e->size;) {
            unsigned n = e->size - done;
            if (n > sizeof buf)
                n = sizeof buf;
            require(pread(fd, buf, n, e->offset + done) == n);
            require(write(out, buf, n) == n);
            done += n;
        }
        require(!close(out));
    }
    return 0;
}
