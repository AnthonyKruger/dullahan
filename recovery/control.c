// RH3 boot control, one target slot per binary. No device path or slot argument in production.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <linux/reboot.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

enum { PAGE_BYTES = 4096, CONTROL = 2048, A = 12, B = 14 };
static _Alignas(PAGE_BYTES) uint8_t page[PAGE_BYTES], check[PAGE_BYTES];

static uint32_t crc(const uint8_t *data) {
    uint32_t value = ~0U;
    for (int i=0; i<28; i++) {
        value ^= data[i];
        for (int bit=0; bit<8; bit++)
            value = (value >> 1) ^ ((value & 1) ? 0xedb88320U : 0);
    }
    return ~value;
}

static int valid(const uint8_t *r) {
    uint32_t stored;
    memcpy(&stored, r+28, 4);
    return !memcmp(r+4,"BCAB",4) && r[8]==1 && (r[9]&7)==2 && stored==crc(r);
}

static int current(void) {
#ifdef FIXTURE
    return getenv("SLOT") ? getenv("SLOT")[0] : '?';
#else
    char line[8192];
    FILE *f=fopen("/proc/cmdline","r");
    if (!f || !fgets(line,sizeof line,f) || !strchr(line,'\n')) return '?';
    fclose(f);
    int slot='?';
    for (char *p=strtok(line," \n"); p; p=strtok(NULL," \n")) {
        if (strncmp(p,"androidboot.slot_suffix=",24)) continue;
        if (slot!='?' || (strcmp(p+24,"_a") && strcmp(p+24,"_b"))) return '?';
        slot=p[25];
    }
    return slot;
#endif
}

static int control(int write_mode) {
    int slot=current();
    int flags=(write_mode ? O_RDWR|O_SYNC : O_RDONLY) | O_NOFOLLOW | O_CLOEXEC;
#ifdef FIXTURE
    int fd=open("fixture",flags);
#else
    int fd=open("/dev/rh3-para",flags|O_DIRECT|(write_mode ? O_EXCL : 0));
    struct stat st;
    uint64_t capacity=0;
    int logical=0;
    if (fd<0 || fstat(fd,&st) || !S_ISBLK(st.st_mode) || st.st_rdev!=makedev(8,35)
        || ioctl(fd,BLKGETSIZE64,&capacity) || capacity!=524288
        || ioctl(fd,BLKSSZGET,&logical) || logical!=PAGE_BYTES) {
        puts("Unexpected or unavailable para device");
        return 1;
    }
#endif
    if (fd<0 || flock(fd,write_mode?LOCK_EX:LOCK_SH) ||
        pread(fd,page,sizeof page,0)!=sizeof page) { perror("read para"); return 1; }
    uint8_t *r=page+CONTROL;
    if (!valid(r)) { puts("Invalid boot control header or CRC"); return 1; }
    if (write_mode) {
#ifdef SERVER_SLOT
        enum { target=B, fallback=A, letter='b' };
#else
        enum { target=A, fallback=B, letter='a' };
#endif
        if (slot!=letter || !(r[target]&15) || !(r[fallback]&15) || !(r[fallback]&128) ||
            (r[A+1]&1) || (r[B+1]&1) || (r[target]&15)<(r[fallback]&15)) {
            puts("Unsafe slot state, confirmation refused");
            return 1;
        }
        char label=letter-'a'+'A';
        if (r[target]&128) { printf("%c already successful\n",label); return 0; }
        if (!(r[target]&112)) { printf("No %c retries left\n",label); return 1; }
        if (pread(fd,check,sizeof check,0)!=sizeof check || memcmp(page,check,sizeof page)) {
            puts("Boot metadata changed"); return 1;
        }
        r[target]|=128;
        uint32_t sum=crc(r);
        memcpy(r+28,&sum,4);
        if (pwrite(fd,page,sizeof page,0)!=sizeof page || fsync(fd) ||
            pread(fd,check,sizeof check,0)!=sizeof check ||
            memcmp(page,check,sizeof page) || !valid(check+CONTROL)) {
            puts("Confirmation write or verification failed");
            return 1;
        }
        printf("%c confirmed and verified\n",label);
    } else {
        printf("active=%c crc=valid\n",slot);
        for (int i=A; i<=B; i+=2)
            printf("%c priority=%u retries=%u successful=%u verity_error=%u\n",
                   i==A?'A':'B', r[i]&15,(r[i]>>4)&7,r[i]>>7,r[i+1]&1);
    }
    return 0;
}

int main(int argc,char **argv) {
    if (argc!=2) return 2;
    if (!strcmp(argv[1],"status")) return control(0);
    if (!strcmp(argv[1],"confirm")) return control(1);
#ifndef FIXTURE
    if (!strcmp(argv[1],"reboot") || !strcmp(argv[1],"fastboot")) {
        sync();
        if (!strcmp(argv[1],"fastboot"))
            syscall(SYS_reboot,LINUX_REBOOT_MAGIC1,LINUX_REBOOT_MAGIC2,LINUX_REBOOT_CMD_RESTART2,"bootloader");
        else
            syscall(SYS_reboot,LINUX_REBOOT_MAGIC1,LINUX_REBOOT_MAGIC2,LINUX_REBOOT_CMD_RESTART,0);
        perror("restart");
        return 1;
    }
#endif
    return 2;
}
