// Receive only the lab's Android diagnostic log datagrams in its RAM namespace.
// Emit a fixed category only. Never forward raw messages or keys.
#include <sys/socket.h>
#include <sys/un.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main() {
    int fd=socket(AF_UNIX,SOCK_DGRAM|SOCK_CLOEXEC,0);
    sockaddr_un addr{};
    addr.sun_family=AF_UNIX;
    strcpy(addr.sun_path,"/dev/socket/logdw");
    if (fd<0 || bind(fd,(sockaddr*)&addr,sizeof addr)<0) return 1;
    char buf[8192];
    const char* fields[]={"open km context failed","open km session failed","TEEC_InitializeContext","TEEC_OpenSession","TEEC_InvokeCommand","ut_keymaster","teei_client","isee_tee","hwservicemanager.ready","property","SELinux","denied","Unknown","abort","failed","not found","No such file","Permission denied","VINTF","register","connect","not initialized","keymaster","Keymaster","unsupported","not ready","timeout","service manager","version","not available","not running","invalid","Device","open","teei","TEE","soter","KM_ERROR","tee_daemon","wait","beanpod","driver","hwservice","Failed","Error"};
    setbuf(stdout,nullptr);
    for (int i=0;i<80;++i) {
        ssize_t n=recv(fd,buf,sizeof buf,0);
        if (n<12) return 1;
        if(buf[11]<4) continue;
        printf("log[%u]",(unsigned char)buf[11]);
        for(auto word:fields) if(memmem(buf,n,word,strlen(word))) printf(" %s",word);
        puts("");
    }
}
