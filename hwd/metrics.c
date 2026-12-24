// Independent consumer of hwd's short safety window. Never writes to sensors.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifndef RUN
#define RUN "/run/"
#endif
#define DIRNAME RUN "metrics"
#define SETTING RUN "metrics.hours"
enum { DEFAULT_HOURS = 24, MAX_HOURS = 168 };

static long now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_BOOTTIME, &t)) exit(1);
    return t.tv_sec;
}

static int parse(const char *s, int max)
{
    if (!*s || s[strspn(s,"0123456789")]) return -1;
    long n = strtol(s, NULL, 10);
    return n <= max ? (int)n : -1;
}

static int hours(void)
{
    FILE *f = fopen(SETTING, "r");
    if (!f) return errno == ENOENT ? DEFAULT_HOURS : -1;
    char s[16];
    int result = -1;
    if (fgets(s, sizeof s, f) && strchr(s,'\n') && fgetc(f)==EOF) {
        s[strcspn(s,"\n")] = 0;
        result = parse(s, MAX_HOURS);
    }
    fclose(f);
    return result;
}

static int setting(const char *s)
{
    int n = parse(s, MAX_HOURS);
    if (n < 0) return 2;
    char path[] = SETTING ".XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0) return 1;
    int ok = dprintf(fd,"%d\n",n)>0;
    if (close(fd) || !ok || rename(path,SETTING)) {
        unlink(path);
        return 1;
    }
    return 0;
}

// Each row contains the raw hwd sample plus separately timestamped controller
// data. Empty cells represent missing readings, including invalid vendor SOC.
enum { TIME, CPU, BAT, CHG, CHG2, PMIC, AP, TEMP, UV, UA, GAUGE, SOC, NET, GAPS,
       POLL, DISABLED, USB, REASON, FIELDS };
static const char header[] =
    "uptime_s,cpu_mC,battery_mC,charger_mC,charger2_mC,pmic_mC,ap_mC,"
    "battery_dC,voltage_uV,current_uA,gauge_s,estimated_percent,net_mAh,"
    "gaps,charge_s,disabled,usb,reason";
typedef char row[FIELDS][48];

static void get(row r, int i, const char *line, const char *key)
{
    const char *start = strstr(line,key);
    if (!start) return;
    start += strlen(key);
    size_t len = strcspn(start," \r\n");
    const char *allowed = i == REASON ? "abcdefghijklmnopqrstuvwxyz-0123456789" : "-0123456789.";
    if (len && len < sizeof r[i] && strspn(start,allowed)==len)
        memcpy(r[i],start,len);
}

static long collect(row r)
{
    FILE *f = fopen(RUN "hwd.history","r");
    if (!f) return -1;
    char line[512];
    static const char *zones[] = {"mtktscpu ", "mtktsbattery ", "mtktscharger ",
                                  "mtktscharger2 ", "mtktspmic ", "mtktsAP "};
    if (fgets(line,sizeof line,f)) get(r,TIME,line,"uptime_s=");
    while (fgets(line,sizeof line,f) && strncmp(line,"uptime_s=",9)) {
        for (int i=0; i<6; ++i)
            if (!strncmp(line,zones[i],strlen(zones[i]))) get(r,CPU+i,line," mC=");
        if (!strncmp(line,"battery ",8)) {
            get(r,TEMP,line," tenths_C=");
            get(r,UV,line," uV=");
            get(r,UA,line," uA=");
        }
    }
    fclose(f);
    long t = strtol(r[TIME],NULL,10), age = now()-t;
    if (!r[TIME][0] || age<0 || age>10) return -1;
    f = fopen(RUN "gauge.history","r");
    if (f) {
        if (fgets(line,sizeof line,f)) {
            get(r,GAUGE,line,"t=");
            get(r,SOC,line," estimated_percent=");
            get(r,NET,line," net_mAh=");
            get(r,GAPS,line," gaps=");
        }
        fclose(f);
    }
    f = fopen(RUN "charge.status","r");
    if (f) {
        if (fgets(line,sizeof line,f)) {
            get(r,POLL,line,"now=");
            get(r,DISABLED,line," disabled=");
            get(r,USB,line," usb=");
            get(r,REASON,line," reason=");
        }
        fclose(f);
    }
    return t;
}

static void path(char *name, long hour)
{
    snprintf(name,256,DIRNAME "/%ld.csv",hour);
}

static int record(void)
{
    int lock = open(RUN "metrics.lock",O_CREAT|O_WRONLY|O_NOFOLLOW,0600);
    if (lock<0 || flock(lock,LOCK_EX|LOCK_NB)) return 1;
    if (mkdir(DIRNAME,0700) && errno!=EEXIST) return 1;
    long previous=-1, last_hour=-1;
    int last_limit=-1;
    for (;;) {
        long hour=now()/3600;
        int limit=hours();
        char file[256];
        if (limit<0) return 1;
        if (hour!=last_hour || limit!=last_limit) {
            // Keep the partial oldest hour for exact rolling exports.
            for (long i=0;i<=hour && (limit==0 || i<hour-limit);i++) {
                path(file,i);
                if (unlink(file) && errno!=ENOENT) return 1;
            }
            last_hour=hour;
            last_limit=limit;
        }
        if (limit) {
            row r={{0}};
            long t=collect(r);
            if (t>previous) {
                path(file,t/3600);
                FILE *f=fopen(file,"a");
                if (!f) return 1;
                for (int i=0;i<FIELDS;i++) fprintf(f,"%s%c",r[i],i==FIELDS-1?'\n':',');
                int failed=ferror(f);
                if (fclose(f) || failed) return 1;
                previous=t;
            }
        }
        sleep(5);
    }
}

static int dump(int minutes)
{
    int limit=hours();
    if (limit<0 || minutes<0) return 2;
    long end=now(), start=end-60*(minutes && minutes<limit*60 ? minutes : limit*60);
    puts(header);
    if (!limit) return 0;
    if (start<0) start=0;
    long last=-1;
    for (long i=start/3600;i<=end/3600;i++) {
        char file[256],line[1024];
        path(file,i);
        FILE *f=fopen(file,"r");
        if (!f) {
            if (errno==ENOENT) continue;
            return 1;
        }
        while (fgets(line,sizeof line,f)) {
            long t=strtol(line,NULL,10);
            if (t>=start && t<=end && t>last && strchr(line,'\n')) {
                fputs(line,stdout);
                last=t;
            }
        }
        if (ferror(f) || fclose(f)) return 1;
    }
    return ferror(stdout) ? 1 : 0;
}

int main(int argc,char **argv)
{
    umask(077);
    if (argc==2 && !strcmp(argv[1],"record")) return record();
    if (argc==3 && !strcmp(argv[1],"retain")) return setting(argv[2]);
    if (argc==2 && !strcmp(argv[1],"hours")) {
        int n=hours();
        if (n<0) return 1;
        printf("%d\n",n);
        return 0;
    }
    if ((argc==2 || argc==3) && !strcmp(argv[1],"export"))
        return dump(argc==2 ? 0 : parse(argv[2],MAX_HOURS*60));
    fputs("usage: metrics record | retain HOURS | hours | export [MINUTES]\n",stderr);
    return 2;
}
