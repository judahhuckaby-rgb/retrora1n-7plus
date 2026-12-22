#ifndef PLUS_PREFS_H
#define PLUS_PREFS_H
/* Settings > iPhone 7 Plus (plus_settings.plist, shown by PreferenceLoader) saves here. Every read falls back to the
   caller's default when the file or key is missing. CoreFoundation is resolved with dlsym, like the other helpers. */
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

#define PLUS_PREFS_PATH "/private/var/mobile/Library/Preferences/com.skeuse.plus.plist"
#define PLUS_PREFS_CHANGED "com.skeuse.plus/changed"   /* Darwin notification Settings posts after a change */
#define PLUS_FORCE     "com.skeuse.plus/force"      /* skeuse_force: a finger is pressing hard */
#define PLUS_FORCE_HIT "com.skeuse.plus/forcehit"   /* an app used it */

static const void *plus_prefs_load(const char *path) __attribute__((unused));
static const void *plus_prefs_load(const char *path) {
    static uint8_t buf[32768];
    int fd = open(path, O_RDONLY);
    if (fd < 0) return NULL;
    size_t have = 0;
    for (;;) {
        long n = read(fd, buf + have, sizeof buf - have);
        if (n <= 0) break;
        have += (size_t)n;
        if (have == sizeof buf) break;
    }
    close(fd);
    if (!have || have == sizeof buf) return NULL;
    const void *(*mkdata)(const void *, const uint8_t *, long) = dlsym(RTLD_DEFAULT, "CFDataCreate");
    const void *(*parse)(const void *, const void *, unsigned long, long *, const void **) =
        dlsym(RTLD_DEFAULT, "CFPropertyListCreateWithData");
    unsigned long (*type)(const void *) = dlsym(RTLD_DEFAULT, "CFGetTypeID");
    unsigned long (*dict)(void) = dlsym(RTLD_DEFAULT, "CFDictionaryGetTypeID");
    void (*release)(const void *) = dlsym(RTLD_DEFAULT, "CFRelease");
    if (!mkdata || !parse || !type || !dict || !release) return NULL;
    const void *data = mkdata(NULL, buf, (long)have);
    if (!data) return NULL;
    const void *plist = parse(NULL, data, 0, NULL, NULL);
    release(data);
    if (plist && type(plist) != dict()) { release(plist); plist = NULL; }
    return plist;
}

/* Number (sliders save floats), rounded and clamped to lo..hi; def when absent or not a number. */
static int plus_prefs_int(const void *prefs, const char *key, int def, int lo, int hi) __attribute__((unused));
static int plus_prefs_int(const void *prefs, const char *key, int def, int lo, int hi) {
    if (!prefs) return def;
    const void *(*mkstr)(const void *, const char *, uint32_t) = dlsym(RTLD_DEFAULT, "CFStringCreateWithCString");
    const void *(*get)(const void *, const void *) = dlsym(RTLD_DEFAULT, "CFDictionaryGetValue");
    unsigned long (*type)(const void *) = dlsym(RTLD_DEFAULT, "CFGetTypeID");
    unsigned long (*number)(void) = dlsym(RTLD_DEFAULT, "CFNumberGetTypeID");
    unsigned char (*value)(const void *, long, void *) = dlsym(RTLD_DEFAULT, "CFNumberGetValue");
    void (*release)(const void *) = dlsym(RTLD_DEFAULT, "CFRelease");
    if (!mkstr || !get || !type || !number || !value || !release) return def;
    const void *k = mkstr(NULL, key, 0x08000100u);
    if (!k) return def;
    const void *v = get(prefs, k);
    release(k);
    if (!v || type(v) != number()) return def;
    float f = (float)def;
    value(v, 5 /* kCFNumberFloat32Type */, &f);
    if (!(f >= (float)lo)) return lo;
    if (f > (float)hi) return hi;
    return (int)(f + 0.5f);
}

static int plus_prefs_bool(const void *prefs, const char *key, int def) __attribute__((unused));
static int plus_prefs_bool(const void *prefs, const char *key, int def) {
    const void *(*mkstr)(const void *, const char *, uint32_t) = dlsym(RTLD_DEFAULT, "CFStringCreateWithCString");
    const void *(*get)(const void *, const void *) = dlsym(RTLD_DEFAULT, "CFDictionaryGetValue");
    unsigned long (*type)(const void *) = dlsym(RTLD_DEFAULT, "CFGetTypeID");
    unsigned long (*boolean)(void) = dlsym(RTLD_DEFAULT, "CFBooleanGetTypeID");
    unsigned char (*value)(const void *) = dlsym(RTLD_DEFAULT, "CFBooleanGetValue");
    void (*release)(const void *) = dlsym(RTLD_DEFAULT, "CFRelease");
    if (!prefs || !mkstr || !get || !type || !boolean || !value || !release) return def;
    const void *k = mkstr(NULL, key, 0x08000100u);
    if (!k) return def;
    const void *v = get(prefs, k);
    release(k);
    if (v && type(v) == boolean()) return value(v) != 0;
    return plus_prefs_int(prefs, key, def, 0, 1);
}
#endif
