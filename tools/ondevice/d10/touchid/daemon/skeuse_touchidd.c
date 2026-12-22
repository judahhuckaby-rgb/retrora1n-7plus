/*
 * Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
 * Copyright (C) 2026  KiwiOnGit
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

/* skeuse_touchidd: iOS 10 BiometricKit bridge for the iOS 6 userland (arm64, run under skeuse_xpc6launch).
   Unix socket /var/run/skeuse_touchid.sock, newline-terminated text commands; events are broadcast to every client. */
typedef struct objc_class *Class; typedef struct objc_object *id; typedef struct objc_selector *SEL; typedef void (*IMP)(void);
typedef long ssize_t; typedef unsigned long size_t; typedef unsigned int socklen_t;
int printf(const char*, ...); int snprintf(char*, size_t, const char*, ...); int fflush(void*); extern void *__stdoutp;
void *dlopen(const char*, int); size_t strlen(const char*); int strncmp(const char*, const char*, size_t); int strcmp(const char*, const char*);
void *memcpy(void*, const void*, size_t); void *memset(void*, int, size_t); char *strchr(const char*, int);
int socket(int, int, int); int bind(int, const void*, socklen_t); int listen(int, int); int accept(int, void*, socklen_t*);
ssize_t read(int, void*, size_t); ssize_t write(int, const void*, size_t); int close(int); int unlink(const char*); int chmod(const char*, unsigned short);
int getsockopt(int, int, int, void*, socklen_t*); int proc_pidpath(int, void*, unsigned int); int fcntl(int, int, ...); char *realpath(const char *, char *);
Class objc_getClass(const char*); SEL sel_registerName(const char*); void objc_msgSend(void);
Class objc_allocateClassPair(Class, const char*, size_t); void objc_registerClassPair(Class); char class_addMethod(Class, SEL, IMP, const char*);
typedef const void *CFTypeRef; typedef const void *CFStringRef; typedef void *CFRunLoopRef; typedef void *CFSocketRef; typedef void *CFRunLoopSourceRef; typedef double CFTimeInterval;
extern CFStringRef kCFRunLoopDefaultMode; extern CFStringRef kCFRunLoopCommonModes;
typedef struct { long version; void *info; void *retain, *release, *copyDescription; } CFSocketContext;
typedef void (*CFSocketCallBack)(CFSocketRef, unsigned long, CFTypeRef, const void*, void*);
CFSocketRef CFSocketCreateWithNative(void*, int, unsigned long, CFSocketCallBack, const CFSocketContext*);
CFRunLoopSourceRef CFSocketCreateRunLoopSource(void*, CFSocketRef, long); void CFSocketInvalidate(CFSocketRef);
CFRunLoopRef CFRunLoopGetMain(void); void CFRunLoopAddSource(CFRunLoopRef, CFRunLoopSourceRef, CFStringRef); void CFRunLoopRun(void); void CFRelease(CFTypeRef);
typedef void *CFRunLoopTimerRef; typedef void (*CFRunLoopTimerCallBack)(CFRunLoopTimerRef, void*);
double CFAbsoluteTimeGetCurrent(void); CFRunLoopTimerRef CFRunLoopTimerCreate(void*, double, double, unsigned long, long, CFRunLoopTimerCallBack, void*);
void CFRunLoopAddTimer(CFRunLoopRef, CFRunLoopTimerRef, CFStringRef);
#define MSG(ret, ...) ((ret (*)(__VA_ARGS__))objc_msgSend)
#define S(x) sel_registerName(x)
#define kCFSocketReadCallBack 1
#define MAXC 16
static struct { int fd; CFSocketRef s; char buf[512]; int n; } cl[MAXC];
static id mgr; static int want_match, busy_enroll, matching, unlock_match;
static void logf_(const char *m){ printf("%s\n", m); fflush(__stdoutp); }
static void broadcast(const char *line){ size_t l=strlen(line); for(int i=0;i<MAXC;i++) if(cl[i].fd>0){ write(cl[i].fd,line,l); write(cl[i].fd,"\n",1); } }
static void reply(int fd, const char *line){ write(fd,line,strlen(line)); write(fd,"\n",1); }
static const char *cstr(id s){ return s ? MSG(const char*,id,SEL)(s,S("UTF8String")) : ""; }
static const char *uuidof(id ident){ id u=MSG(id,id,SEL)(ident,S("uuid")); return u ? cstr(MSG(id,id,SEL)(u,S("UUIDString"))) : ""; }
static id identities(void){ return MSG(id,id,SEL,id)(mgr,S("identities:"),(id)0); }
static id find(const char *uuid){ id a=identities(); unsigned long n=MSG(unsigned long,id,SEL)(a,S("count"));
  for(unsigned long i=0;i<n;i++){ id x=MSG(id,id,SEL,unsigned long)(a,S("objectAtIndex:"),i); if(!strcmp(uuidof(x),uuid)) return x; } return 0; }
static void start_match(void){ if(matching||busy_enroll) return; int r;
  if(unlock_match){   /* on a match the SEP itself unlocks the keybag, as on the iOS 10 lock screen */
    id yes=MSG(id,id,SEL,char)((id)objc_getClass("NSNumber"),S("numberWithBool:"),1), key=MSG(id,id,SEL,const char*)((id)objc_getClass("NSString"),S("stringWithUTF8String:"),"BKOptionMatchForUnlock");
    r=MSG(int,id,SEL,id,id)(mgr,S("match:withOptions:"),(id)0,MSG(id,id,SEL,id,id)((id)objc_getClass("NSDictionary"),S("dictionaryWithObject:forKey:"),yes,key));
  } else r=MSG(int,id,SEL,id)(mgr,S("match:"),(id)0);
  matching=(r==0); char b[64]; snprintf(b,64,"MATCH_ARMED %d",r); broadcast(b); }
static void rearm(CFRunLoopTimerRef t, void *i){ if(want_match && !busy_enroll) start_match(); }
static void rearm_later(double secs){ CFRunLoopAddTimer(CFRunLoopGetMain(), CFRunLoopTimerCreate(0, CFAbsoluteTimeGetCurrent()+secs, 0, 0, 0, rearm, 0), kCFRunLoopCommonModes); }
/* delegate */
static void d_status(id s, SEL c, unsigned m){ char b[64];
  if(m==63) broadcast("FINGER_ON"); else if(m==64) broadcast("FINGER_OFF");
  snprintf(b,64,"%s %u", busy_enroll?"ENROLL_STATUS":"STATUS", m); broadcast(b); }
static void d_progress(id s, SEL c, id info){ char b[96];
  snprintf(b,96,"ENROLL_PROGRESS %ld %d", MSG(long,id,SEL)(info,S("progress")), MSG(int,id,SEL)(info,S("message"))); broadcast(b); }
static void d_enroll(id s, SEL c, id ident){ char b[128]; busy_enroll=0;
  if(ident) snprintf(b,128,"ENROLL_DONE %s", uuidof(ident)); else snprintf(b,128,"ENROLL_FAIL"); broadcast(b);
  if(want_match) rearm_later(0.5); }
static void d_match(id s, SEL c, id ident, id d){ char b[1024]; matching=0;
  if(d){ snprintf(b,sizeof b,"MATCH_DETAILS %s", cstr(MSG(id,id,SEL)(d,S("description")))); for(char *p=b;*p;p++) if(*p=='\n') *p=' '; broadcast(b); }
  if(ident) snprintf(b,128,"MATCH_OK %s", uuidof(ident)); else snprintf(b,128,"MATCH_FAIL"); broadcast(b);
  if(want_match) rearm_later(ident ? 1.0 : 0.3); }
static void d_tupd(id s, SEL c, id i, id d){ }
/* commands */
static void command(int fd, char *line){
  char b[256];
  if(!strcmp(line,"STATE")){ id a=identities();
    snprintf(b,256,"STATE capable=%d count=%lu max=%ld calibrated=%ld", (int)MSG(char,id,SEL)(mgr,S("isTouchIDCapable")), a?MSG(unsigned long,id,SEL)(a,S("count")):0UL,
      MSG(long,id,SEL,int)(mgr,S("getMaxIdentityCount:"),1), MSG(long,id,SEL)(mgr,S("getSensorCalibrationStatus"))); reply(fd,b); }
  else if(!strcmp(line,"LIST")){ id a=identities(); unsigned long n=a?MSG(unsigned long,id,SEL)(a,S("count")):0;
    for(unsigned long i=0;i<n;i++){ id x=MSG(id,id,SEL,unsigned long)(a,S("objectAtIndex:"),i);
      snprintf(b,256,"ID %s\t%s", uuidof(x), cstr(MSG(id,id,SEL)(x,S("name")))); reply(fd,b); }
    reply(fd,"END"); }
  else if(!strcmp(line,"ENROLL")){ if(matching){ MSG(void,id,SEL)(mgr,S("cancel")); matching=0; }
    busy_enroll=1; int r=MSG(int,id,SEL,int,unsigned,id)(mgr,S("enroll:forUser:withOptions:"),1,501,(id)0);
    if(r){ busy_enroll=0; snprintf(b,256,"ENROLL_FAIL %d",r); reply(fd,b); } else reply(fd,"ENROLL_STARTED"); }
  else if(!strcmp(line,"CANCEL")){ MSG(void,id,SEL)(mgr,S("cancel")); busy_enroll=0; matching=0; reply(fd,"CANCELLED"); if(want_match) rearm_later(0.3); }
  else if(!strncmp(line,"DELETE ",7)){ id x=find(line+7); int r=x?MSG(int,id,SEL,id)(mgr,S("removeIdentity:"),x):-1; snprintf(b,256,"DELETED %d",r); reply(fd,b); }
  else if(!strncmp(line,"RENAME ",7)){ char *sp=strchr(line+7,' '); if(!sp){ reply(fd,"ERR"); return; } *sp=0;
    id x=find(line+7); int r=-1;
    if(x){ id nm=MSG(id,id,SEL,const char*)((id)objc_getClass("NSString"),S("stringWithUTF8String:"),sp+1); MSG(void,id,SEL,id)(x,S("setName:"),nm); r=MSG(int,id,SEL,id)(mgr,S("updateIdentity:"),x); }
    snprintf(b,256,"RENAMED %d",r); reply(fd,b); }
  else if(!strcmp(line,"MATCH_START")||!strcmp(line,"MATCH_START_UNLOCK")){ unlock_match=line[11]!=0; want_match=1; start_match(); }
  else if(!strcmp(line,"MATCH_STOP")){ want_match=0;   /* biometrickitd goes on scanning after a match, so always cancel */
    if(!busy_enroll){ MSG(void,id,SEL)(mgr,S("cancel")); matching=0; } reply(fd,"MATCH_STOPPED"); }
  else reply(fd,"ERR unknown");
}
static void drop(int i){ CFSocketInvalidate(cl[i].s); CFRelease(cl[i].s); close(cl[i].fd); cl[i].fd=0;
  int any=0; for(int k=0;k<MAXC;k++) if(cl[k].fd>0) any=1;
  if(!any && want_match){ want_match=0; if(matching){ MSG(void,id,SEL)(mgr,S("cancel")); matching=0; } } }
static void on_client(CFSocketRef s, unsigned long t, CFTypeRef a, const void *d, void *info){
  int i=(int)(long)info; ssize_t n=read(cl[i].fd, cl[i].buf+cl[i].n, sizeof cl[i].buf-1-cl[i].n);
  if(n<=0){ drop(i); return; }
  cl[i].n+=n; cl[i].buf[cl[i].n]=0; char *p;
  while((p=strchr(cl[i].buf,'\n'))){ *p=0; if(p>cl[i].buf && p[-1]=='\r') p[-1]=0; command(cl[i].fd, cl[i].buf);
    int rest=cl[i].n-(int)(p+1-cl[i].buf); memcpy(cl[i].buf,p+1,rest); cl[i].n=rest; cl[i].buf[rest]=0; }
  if(cl[i].n>=(int)sizeof cl[i].buf-1) drop(i); }
static int allowed(int fd){ int pid=0; socklen_t l=sizeof pid; char path[1024];
  if(getsockopt(fd, 0 /*SOL_LOCAL*/, 2 /*LOCAL_PEERPID*/, &pid, &l)!=0 || pid<=0) return 0;
  unsigned cred[32]; socklen_t cl2=sizeof cred;
  if(getsockopt(fd, 0, 1 /*LOCAL_PEERCRED*/, cred, &cl2)==0 && cred[1]==0) return 1; /* xucred.cr_uid == root */
  memset(path,0,sizeof path); if(proc_pidpath(pid,path,sizeof path)<=0) return 0;
  if(!strcmp(path,"/System/Library/CoreServices/SpringBoard.app/SpringBoard") || !strcmp(path,"/Applications/Preferences.app/Preferences")) return 1;
  /* Cydia can stash /Applications (symlink to /var/stash/...): proc_pidpath gives the resolved path then */
  char expected[1024]; return realpath("/Applications/Preferences.app/Preferences", expected) && !strcmp(path, expected); }
static void on_accept(CFSocketRef s, unsigned long t, CFTypeRef a, const void *d, void *info){
  int fd=accept(*(int*)info,0,0); if(fd<0) return;
  if(!allowed(fd)){ reply(fd,"ERR denied"); close(fd); return; }
  for(int i=0;i<MAXC;i++) if(cl[i].fd<=0){ CFSocketContext c={0,(void*)(long)i,0,0,0};
      cl[i].fd=fd; cl[i].n=0; cl[i].s=CFSocketCreateWithNative(0,fd,kCFSocketReadCallBack,on_client,&c);
      CFRunLoopAddSource(CFRunLoopGetMain(), CFSocketCreateRunLoopSource(0,cl[i].s,0), kCFRunLoopCommonModes); reply(fd,"HELLO skeuse_touchidd 1"); return; }
  reply(fd,"ERR full"); close(fd); }
int main(void){
  dlopen("/System/Library/PrivateFrameworks/BiometricKit.framework/BiometricKit",1);
  Class D=objc_allocateClassPair(objc_getClass("NSObject"),"SKTouchIDDelegate",0);
  class_addMethod(D,S("statusMessage:"),(IMP)d_status,"v@:I");
  class_addMethod(D,S("enrollProgress:"),(IMP)d_progress,"v@:@");
  class_addMethod(D,S("enrollResult:"),(IMP)d_enroll,"v@:@");
  class_addMethod(D,S("matchResult:withDetails:"),(IMP)d_match,"v@:@@");
  class_addMethod(D,S("templateUpdate:withDetails:"),(IMP)d_tupd,"v@:@@");
  objc_registerClassPair(D);
  mgr=MSG(id,id,SEL)((id)objc_getClass("BiometricKit"),S("manager"));
  if(!mgr){ logf_("no BiometricKit manager"); return 1; }
  MSG(void,id,SEL,id)(mgr,S("setDelegate:"),MSG(id,id,SEL)(MSG(id,id,SEL)((id)D,S("alloc")),S("init")));
  static int lfd; lfd=socket(1,1,0); struct { unsigned char len, fam; char path[104]; } sa; memset(&sa,0,sizeof sa);
  const char *P="/var/run/skeuse_touchid.sock"; sa.fam=1; memcpy(sa.path,P,strlen(P)); sa.len=sizeof sa;
  unlink(P); if(bind(lfd,&sa,sizeof sa)||listen(lfd,8)){ logf_("bind/listen failed"); return 1; } chmod(P,0666);
  CFSocketContext c={0,&lfd,0,0,0}; CFSocketRef ls=CFSocketCreateWithNative(0,lfd,kCFSocketReadCallBack,on_accept,&c);
  CFRunLoopAddSource(CFRunLoopGetMain(), CFSocketCreateRunLoopSource(0,ls,0), kCFRunLoopCommonModes);
  logf_("skeuse_touchidd ready"); CFRunLoopRun(); return 0; }
