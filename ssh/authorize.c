// OpenSSH runs this as a separate unprivileged user. No access to LUKS,
// the Body's private key, SSH sessions, or the operator's home.
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifndef RATE_DIR
#define RATE_DIR "/srv/.ssh-rate"
#define PUBLIC "/etc/ssh-head"
#define BOOT "/proc/sys/kernel/random/boot_id"
#endif

static int line(const char *path, char *s, int n) {
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    int valid = fgets(s,n,f) && strchr(s,'\n') && fgetc(f)==EOF && !ferror(f);
    fclose(f);
    if (valid) s[strlen(s)-1]=0;
    return valid;
}

int main(int argc,char **argv) {
    umask(077);
    int dir=open(RATE_DIR,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);
    char boot[40], previous[40], state[96], key[100], extra;
    struct timespec now;
    if (argc!=3 || dir<0 || flock(dir,LOCK_EX) || fchdir(dir) ||
        !line(BOOT,boot,sizeof boot) || strlen(boot)!=36 ||
        !line("last",state,sizeof state) || clock_gettime(CLOCK_BOOTTIME,&now)) return 1;
    if (strcmp(state,"-")) {
        long when;
        if (sscanf(state,"%36[0-9a-f-] %ld%c",previous,&when,&extra)!=2 ||
            strlen(previous)!=36 || when<0) return 1;
        if (strcmp(previous,boot)) when=0;
        if (now.tv_sec-when<30) return 0;
    }
    if (!line(PUBLIC,key,sizeof key) || strncmp(key,"ssh-ed25519 ",12) || strlen(key)!=80) return 1;
    if (!strcmp(argv[1],"ssh-ed25519") && !strcmp(key+12,argv[2])) {
        // A public key offer alone cannot clear the penalty. sshd still
        // verifies the signature against this single authorized key.
        printf("restrict,pty %s\n",key);
        return 0;
    }
    int fd=open("next",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
    if (fd<0 || dprintf(fd,"%s %ld\n",boot,(long)now.tv_sec)<0 ||
        fsync(fd) || close(fd) || rename("next","last") || fsync(dir)) return 1;
    return 0;
}
