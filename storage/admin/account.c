// Single local administrator. Never setuid. Invoked by getty or the installer.
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <grp.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/reboot.h>
#include <sys/mount.h>
#include <sys/vfs.h>
#include <linux/magic.h>
#include <termios.h>
#include <ctype.h>

extern int argon2id_hash_encoded(uint32_t,uint32_t,uint32_t,const void *,size_t,
                                const void *,size_t,size_t,char *,size_t);
extern int argon2id_verify(const char *,const void *,size_t);
#define ID 1001
#define PREFIX "$argon2id$v=19$m=65536,t=4,p=2$"

static int valid(const char *s) {
    if (!islower((unsigned char)*s) || strlen(s)>31 ||
        strspn(s,"abcdefghijklmnopqrstuvwxyz0123456789_-")!=strlen(s)) return 0;
    const char *reserved[]={"root","daemon","bin","sys","nobody","operator","sshd","system","shell","sync",NULL};
    for (int i=0;reserved[i];++i) if (!strcmp(s,reserved[i])) return 0;
    return 1;
}

static int line(FILE *f,char *out,size_t n) {
    int c;
    size_t i=0;
    while ((c=fgetc(f))!='\n') {
        if (c<32 || c>126 || i+1>=n) return 0;
        out[i++]=c;
    }
    out[i]=0;
    return 1;
}

static int create(const char *name) {
    char password[129],hash[160];
    unsigned char salt[16];
    size_t n=fread(password,1,sizeof password,stdin);
    if (!valid(name) || n<16 || n>128 || ferror(stdin) ||
        getrandom(salt,sizeof salt,0)!=sizeof salt) return 1;
    for (size_t i=0;i<n;i++) if (password[i]<32 || password[i]>126) return 1;
    int error=argon2id_hash_encoded(4,65536,2,password,n,salt,sizeof salt,32,hash,sizeof hash)
        || argon2id_verify(hash,password,n);
    explicit_bzero(password,sizeof password);
    if (error) return 1;
    return printf("%s\n%s\n",name,hash)<0 || fflush(stdout)!=0;
}

static int read_account(char *name,char *hash) {
    int fd=open("/srv/.admin",O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    struct stat st;
    if (fd<0 || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_uid ||
        (st.st_mode & 0777)!=0600 || st.st_nlink!=1) return 0;
    FILE *f=fdopen(fd,"r");
    return f && line(f,name,32) && valid(name) && line(f,hash,160) &&
        !strncmp(hash,PREFIX,strlen(PREFIX)) && fgetc(f)==EOF && !ferror(f) && !fclose(f);
}

static int login_ok(const char *name,const char *hash) {
    char user[32],pw[129];
    struct termios saved,t;
    printf("Admin login: ");
    if (!line(stdin,user,sizeof user) || tcgetattr(0,&saved)) return 0;
    t=saved;
    t.c_lflag &= ~(ECHO|ECHONL);
    if (tcsetattr(0,TCSAFLUSH,&t)) return 0;
    printf("Password: ");
    int ok=line(stdin,pw,sizeof pw);
    if (tcsetattr(0,TCSAFLUSH,&saved)) return 0;
    puts("");
    ok=ok && !argon2id_verify(hash,pw,strlen(pw)) && !strcmp(name,user);
    explicit_bzero(pw,sizeof pw);
    return ok;
}

static int shell(const char *name, const char *command) {
    if (setgroups(0,NULL) || setgid(ID) || setuid(ID) || getuid()!=ID ||
        geteuid()!=ID || prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0) || chdir("/srv/home")) return 1;
    if (clearenv() || setenv("USER",name,1) || setenv("LOGNAME",name,1) ||
        setenv("HOME","/srv/home",1) || setenv("TERM","vt100",1) ||
        setenv("PATH","/bin",1) || setenv("PS1","dullahan$ ",1)) return 1;
    if (command) execl("/bin/busybox","busybox","ash","-c",command,(char *)NULL);
    execl("/bin/busybox","busybox","ash","-i",(char *)NULL);
    return 1;
}

static int restart(void) {
    // /srv is a bind of /data/state. The detached /data mount is still
    // pinned by the system loop device. A bind-only remount leaves it dirty.
    struct statfs fs;
    int fd=open("/srv",O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (fd<0 || fstatfs(fd,&fs) || fs.f_type!=EXT4_SUPER_MAGIC) {
        puts("Reboot refused: persistent ext4 unavailable");
        return 1;
    }
    if (syncfs(fd) ||
        mount(NULL,"/srv",NULL,MS_REMOUNT|MS_RDONLY|MS_NODEV|MS_NOSUID|MS_NOEXEC,NULL) ||
        syncfs(fd)) {
        perror("Reboot refused: cannot quiesce persistent storage");
        return 1;
    }
    close(fd);
    puts("Persistent ext4 remounted read-only. Restarting.");
    sync();
    reboot(RB_AUTOBOOT);
    perror("Restart failed: persistent storage is read-only");
    return 1;
}

int main(int argc,char **argv) {
    umask(077);
    if (getuid() || prctl(PR_SET_DUMPABLE,0)) return 1;
#ifdef HEAD_GATE
    if (argc==2 && !strcmp(argv[1],"reboot")) return restart();
    if (argc==3 && !strcmp(argv[1],"run")) return shell("owner",argv[2]);
    return 1;
#endif
    if (argc==3 && !strcmp(argv[1],"create")) return create(argv[2]);
    if (argc==3 && !strcmp(argv[1],"valid")) return !valid(argv[2]);
    char name[32],hash[160],action[32];
    if (!read_account(name,hash)) return 1;
    if (argc==2 && !strcmp(argv[1],"name")) return puts(name)<0;
    if (!isatty(0) || !isatty(1)) return 1;
    setbuf(stdout,NULL);
    if (!login_ok(name,hash)) {
        puts("Login denied");
        sleep(3);
        return 1;
    }
    explicit_bzero(hash,sizeof hash);
    int heads = access("/bin/heads", X_OK)==0;
    int slot = access("/bin/slot", X_OK)==0;
    printf("Welcome %s. Commands: %s%sshell, health, reboot, exit\nadmin> ",name,
           heads?"heads, ":"",slot?"slot, confirm, ":"");
    if (!line(stdin,action,sizeof action)) return 1;
    if (slot && (!strcmp(action,"slot") || !strcmp(action,"confirm")))
        execl("/bin/slot","slot",action,(char *)NULL);
    if (heads && !strcmp(action,"heads")) execl("/bin/heads","heads",(char *)NULL);
    if (!strcmp(action,"shell")) return shell(name,NULL);
    if (!strcmp(action,"health")) execl("/run/hwd","hwd","status",(char *)NULL);
    if (!strcmp(action,"reboot")) return restart();
    return 0;
}
