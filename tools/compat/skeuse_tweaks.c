#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <dirent.h>
#include <pthread.h>
#include <sys/stat.h>
#include <time.h>
#include <mach-o/dyld.h>

typedef const void *CFTypeRef;
#define TDIR "/Library/MobileSubstrate/DynamicLibraries"
void skeuse_ms_patch_msh(void);

static void tlog(const char *fmt, const char *a, const char *b) {
    char t[400]; int n = snprintf(t, sizeof t, "%s[%d] ", getprogname() ? getprogname() : "?", (int)getpid());
    n += snprintf(t + n, sizeof t - n, fmt, a ? a : "", b ? b : "");
    if (n < (int)sizeof t - 1) t[n++] = '\n';
    int fd = open("/private/var/tmp/skeuse_tweaks.log", O_WRONLY | O_CREAT | O_APPEND, 0666);
    if (fd >= 0) { write(fd, t, n); close(fd); }
}

static struct {
    CFTypeRef (*DataCreate)(CFTypeRef, const unsigned char *, long);
    CFTypeRef (*PlistCreate)(CFTypeRef, CFTypeRef, unsigned long, unsigned long *, CFTypeRef *);
    CFTypeRef (*DictGet)(CFTypeRef, CFTypeRef);
    CFTypeRef (*StrCreate)(CFTypeRef, const char *, unsigned);
    long (*ArrCount)(CFTypeRef);
    CFTypeRef (*ArrAt)(CFTypeRef, long);
    int (*StrGetC)(CFTypeRef, char *, long, unsigned);
    unsigned long (*GetTypeID)(CFTypeRef);
    unsigned long (*ArrTypeID)(void), (*StrTypeID)(void), (*DictTypeID)(void);
    int (*NumGetD)(CFTypeRef, int, void *);
    void (*Release)(CFTypeRef);
    CFTypeRef (*MainBundle)(void);
    CFTypeRef (*BundleID)(CFTypeRef);
    void *(*objc_getClass)(const char *);
    const double *cfver;
} F;

static int cfsym(void) {
#define S(f, n) *(void **)&F.f = dlsym(RTLD_DEFAULT, n); if (!F.f) return 0
    S(DataCreate, "CFDataCreate"); S(PlistCreate, "CFPropertyListCreateWithData"); S(DictGet, "CFDictionaryGetValue");
    S(StrCreate, "CFStringCreateWithCString"); S(ArrCount, "CFArrayGetCount"); S(ArrAt, "CFArrayGetValueAtIndex");
    S(StrGetC, "CFStringGetCString"); S(GetTypeID, "CFGetTypeID"); S(ArrTypeID, "CFArrayGetTypeID");
    S(StrTypeID, "CFStringGetTypeID"); S(DictTypeID, "CFDictionaryGetTypeID"); S(NumGetD, "CFNumberGetValue");
    S(Release, "CFRelease"); S(MainBundle, "CFBundleGetMainBundle"); S(BundleID, "CFBundleGetIdentifier");
    S(objc_getClass, "objc_getClass");
    F.cfver = dlsym(RTLD_DEFAULT, "kCFCoreFoundationVersionNumber");
    return F.cfver != NULL;
#undef S
}

static CFTypeRef key(const char *k) { return F.StrCreate(NULL, k, 0x08000100); }
static CFTypeRef dget(CFTypeRef d, const char *k) {
    CFTypeRef ck = key(k), v = F.DictGet(d, ck); F.Release(ck); return v;
}
static int is_str(CFTypeRef v) { return v && F.GetTypeID(v) == F.StrTypeID(); }
static int cstr(CFTypeRef s, char *o, long n) { return is_str(s) && F.StrGetC(s, o, n, 0x08000100); }

static int any_of(CFTypeRef v, int (*m)(const char *)) {
    char b[256];
    if (is_str(v)) return cstr(v, b, sizeof b) && m(b);
    if (!v || F.GetTypeID(v) != F.ArrTypeID()) return 0;
    for (long i = 0, n = F.ArrCount(v); i < n; i++) if (cstr(F.ArrAt(v, i), b, sizeof b) && m(b)) return 1;
    return 0;
}
static int m_exec(const char *s) { const char *n = getprogname(); return n && !strcmp(n, s); }
static int m_class(const char *s) { return F.objc_getClass(s) != NULL; }
static int m_bundle(const char *id) {
    char mb[256]; CFTypeRef b = F.MainBundle(), bi = b ? F.BundleID(b) : NULL;
    if (cstr(bi, mb, sizeof mb) && !strcasecmp(mb, id)) return 1;

    const char *last = strrchr(id, '.'); if (!last) return 0;
    char pat[160]; snprintf(pat, sizeof pat, "/%s.framework/", last + 1);
    for (unsigned i = 0, n = _dyld_image_count(); i < n; i++) {
        const char *p = _dyld_get_image_name(i);
        if (p && strcasestr(p, pat)) return 1;
    }
    return 0;
}

static int filter_ok(CFTypeRef plist) {
    CFTypeRef f = dget(plist, "Filter");
    if (!f || F.GetTypeID(f) != F.DictTypeID()) return 0;
    CFTypeRef cv = dget(f, "CoreFoundationVersion");
    if (cv && F.GetTypeID(cv) == F.ArrTypeID()) {
        double lo = 0, hi = 0; long n = F.ArrCount(cv);
        if (n > 0) F.NumGetD(F.ArrAt(cv, 0), 13, &lo);
        if (n > 1) F.NumGetD(F.ArrAt(cv, 1), 13, &hi);
        if (lo > 0 && *F.cfver < lo) return 0;
        if (hi > 0 && *F.cfver >= hi) return 0;
    }
    char mode[16] = ""; int any = cstr(dget(f, "Mode"), mode, sizeof mode) && !strcmp(mode, "Any");
    int kinds = 0, hits = 0; CFTypeRef v;
    if ((v = dget(f, "Bundles")))     { kinds++; hits += any_of(v, m_bundle); }
    if ((v = dget(f, "Executables"))) { kinds++; hits += any_of(v, m_exec); }
    if ((v = dget(f, "Classes")))     { kinds++; hits += any_of(v, m_class); }
    if (!kinds) return 0;
    return any ? hits > 0 : hits == kinds;
}

static char g_marker[200];
static void rm_marker(void) { unlink(g_marker); }
static void *clear_marker(void *a) { (void)a; sleep(6); unlink(g_marker); return NULL; }

static int skipped(const char *name) {
    if (!strcmp(name, "MobileSafety")) return 1;
    int fd = open("/private/var/tmp/skeuse_tweaks_skip", O_RDONLY); if (fd < 0) return 0;
    char b[1024]; long n = read(fd, b, sizeof b - 1); close(fd); if (n <= 0) return 0;
    b[n] = 0; size_t l = strlen(name);
    for (char *p = b; p && *p; ) {
        char *e = strchr(p, '\n'); size_t k = e ? (size_t)(e - p) : strlen(p);
        if (k == l && !strncmp(p, name, l)) return 1;
        p = e ? e + 1 : NULL;
    }
    return 0;
}

static int cmp(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

__attribute__((constructor))
static void skeuse_tweaks_init(void) {
    const char *prog = getprogname();
    if (!prog || !strcmp(prog, "launchd") || !strcmp(prog, "launchctl") || !strcmp(prog, "sshd")) return;
    extern int skeuse_enh_disabled(const char *key, const char *tmp_off);
    if (skeuse_enh_disabled("tweaks", "/private/var/tmp/skeuse_no_tweaks") || access(TDIR "/../skeuse_no_tweaks", F_OK) == 0 || access("/tmp/.MSSafeMode", F_OK) == 0) return;
    DIR *d = opendir(TDIR);
    if (!d) return;
    static char *names[256]; int nn = 0; struct dirent *e;
    while ((e = readdir(d)) && nn < 256) {
        size_t l = strlen(e->d_name);
        if (l > 6 && !strcmp(e->d_name + l - 6, ".plist")) names[nn++] = strndup(e->d_name, l - 6);
    }
    closedir(d);
    if (!nn || !cfsym()) return;
    qsort(names, nn, sizeof *names, cmp);

    char *want[256]; int nw = 0;
    for (int i = 0; i < nn; i++) {
        char pp[512]; snprintf(pp, sizeof pp, TDIR "/%s.plist", names[i]);
        int fd = open(pp, O_RDONLY); if (fd < 0) { tlog("cannot read %s", pp, ""); continue; }
        static unsigned char buf[16384]; long n = read(fd, buf, sizeof buf); close(fd);
        CFTypeRef data = n > 0 ? F.DataCreate(NULL, buf, n) : NULL;
        CFTypeRef pl = data ? F.PlistCreate(NULL, data, 0, NULL, NULL) : NULL;
        if (pl && F.GetTypeID(pl) == F.DictTypeID() && !skipped(names[i]) && filter_ok(pl)) want[nw++] = names[i];
        if (pl) F.Release(pl);
        if (data) F.Release(data);
    }
    if (!nw) return;

    snprintf(g_marker, sizeof g_marker, "/private/var/tmp/skeuse_tweaks_loading.%s", prog);
    int strikes = 0, fd = open(g_marker, O_RDONLY);
    if (fd >= 0) { char c = 0; if (read(fd, &c, 1) == 1) strikes = c - '0'; close(fd); }
    struct stat sb;
    if (strikes && (stat(g_marker, &sb) || time(NULL) - sb.st_mtime > 25)) strikes = 0;
    /* Three deaths within seconds of starting: leave the tweaks out. SkeuseCanvas stays, because it belongs to the screen
       size backboardd is already showing; without it everything is laid out for the wrong size. Six: leave that out too. */
    if (strikes >= 6) { tlog("SAFE MODE: still dying; loading nothing", "", ""); unlink(g_marker); return; }
    if (strikes >= 3) {
        int canvas = -1;
        for (int i = 0; i < nw; i++) if (!strcmp(want[i], "SkeuseCanvas")) canvas = i;
        tlog("SAFE MODE: died 3 times right after loading tweaks; loading %s", canvas >= 0 ? "SkeuseCanvas only" : "nothing", "");
        if (canvas < 0) { unlink(g_marker); return; }
        want[0] = want[canvas]; nw = 1;
    }
    fd = open(g_marker, O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd >= 0) { char c = '0' + strikes + 1; write(fd, &c, 1); close(fd); }
    atexit(rm_marker);
    pthread_t th; if (!pthread_create(&th, NULL, clear_marker, NULL)) pthread_detach(th);

    void *ms = dlopen("/Library/Frameworks/CydiaSubstrate.framework/CydiaSubstrate", RTLD_NOW | RTLD_GLOBAL);
    if (ms) skeuse_ms_patch_msh(); else tlog("CydiaSubstrate: %s", dlerror(), "");
    for (int i = 0; i < nw; i++) {
        char lp[512]; snprintf(lp, sizeof lp, TDIR "/%s.dylib", want[i]);
        void *h = dlopen(lp, RTLD_NOW | RTLD_GLOBAL);
        tlog(h ? "loaded %s" : "FAILED %s", want[i], "");
        if (!h) tlog("  %s", dlerror(), "");
    }
}
