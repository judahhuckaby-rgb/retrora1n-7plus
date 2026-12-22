#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <dlfcn.h>
#include <stdio.h>
#include <poll.h>
#include "plus_prefs.h"

typedef const void *CFTypeRef;
typedef const void *CFStringRef;
typedef const void *CFAllocatorRef;
typedef void *CFMutableDictionaryRef;
typedef void *CFMutableArrayRef;
typedef const void *CFNumberRef;
typedef const void *CFBooleanRef;
typedef uint32_t io_object_t;
typedef uint32_t io_service_t;
typedef uint32_t io_connect_t;
typedef int IOReturn;

extern CFAllocatorRef kCFAllocatorDefault;
extern CFStringRef CFStringCreateWithCString(CFAllocatorRef alloc, const char *cStr, uint32_t encoding);
extern void CFRelease(CFTypeRef cf);
extern CFMutableDictionaryRef IOServiceMatching(const char *name);
extern io_service_t IOServiceGetMatchingService(uint32_t masterPort, CFMutableDictionaryRef matching);
extern IOReturn IOServiceOpen(io_service_t service, uint32_t owningTask, uint32_t type, io_connect_t *connect);
extern IOReturn IOServiceClose(io_connect_t connect);
extern IOReturn IOObjectRelease(io_object_t object);
extern IOReturn IOConnectCallScalarMethod(io_connect_t conn, uint32_t sel,
    const uint64_t *in, uint32_t inCnt, uint64_t *out, uint32_t *outCnt);
extern IOReturn IOConnectCallStructMethod(io_connect_t conn, uint32_t sel,
    const void *in, size_t inSz, void *out, size_t *outSz);
extern uint32_t mach_task_self_;

static CFMutableDictionaryRef (*p_CFDictCreate)(CFAllocatorRef, long, const void *, const void *);
static void (*p_CFDictSetValue)(CFMutableDictionaryRef, const void *, const void *);
static CFMutableArrayRef (*p_CFArrayCreate)(CFAllocatorRef, long, const void *);
static void (*p_CFArrayAppend)(CFMutableArrayRef, const void *);
static CFNumberRef (*p_CFNumberCreate)(CFAllocatorRef, int, const void *);
static IOReturn (*p_IORegSetCFProps)(io_object_t, CFTypeRef);
static IOReturn (*p_IOConnectMapMemory64)(io_connect_t, uint32_t, uint32_t, uint64_t *, uint64_t *, uint32_t);
static const void *p_kDictKeyCB, *p_kDictValCB, *p_kArrayCB;
static CFBooleanRef p_kTrue, p_kFalse;

#define kCFStringEncodingUTF8 0x08000100u
#define kCFNumberSInt32Type   3

static int resolve_syms(void) {
    *(void **)&p_CFDictCreate  = dlsym(RTLD_DEFAULT, "CFDictionaryCreateMutable");
    *(void **)&p_CFDictSetValue = dlsym(RTLD_DEFAULT, "CFDictionarySetValue");
    *(void **)&p_CFArrayCreate = dlsym(RTLD_DEFAULT, "CFArrayCreateMutable");
    *(void **)&p_CFArrayAppend = dlsym(RTLD_DEFAULT, "CFArrayAppendValue");
    *(void **)&p_CFNumberCreate = dlsym(RTLD_DEFAULT, "CFNumberCreate");
    *(void **)&p_IORegSetCFProps = dlsym(RTLD_DEFAULT, "IORegistryEntrySetCFProperties");
    *(void **)&p_IOConnectMapMemory64 = dlsym(RTLD_DEFAULT, "IOConnectMapMemory64");
    p_kDictKeyCB = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryKeyCallBacks");
    p_kDictValCB = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryValueCallBacks");
    p_kArrayCB   = dlsym(RTLD_DEFAULT, "kCFTypeArrayCallBacks");
    CFBooleanRef *pt = (CFBooleanRef *)dlsym(RTLD_DEFAULT, "kCFBooleanTrue");
    CFBooleanRef *pf = (CFBooleanRef *)dlsym(RTLD_DEFAULT, "kCFBooleanFalse");
    if (pt) p_kTrue = *pt;
    if (pf) p_kFalse = *pf;
    return (p_CFDictCreate && p_CFDictSetValue && p_CFArrayCreate && p_CFArrayAppend &&
            p_CFNumberCreate && p_IORegSetCFProps && p_IOConnectMapMemory64 &&
            p_kDictKeyCB && p_kDictValCB && p_kArrayCB && p_kTrue && p_kFalse);
}

static CFStringRef cfstr(const char *s) {
    return CFStringCreateWithCString(kCFAllocatorDefault, s, kCFStringEncodingUTF8);
}

static CFNumberRef cfint(int32_t v) {
    return p_CFNumberCreate(kCFAllocatorDefault, kCFNumberSInt32Type, &v);
}

static void dict_set_int(CFMutableDictionaryRef d, const char *k, int32_t v) {
    CFStringRef ks = cfstr(k);
    CFNumberRef vn = cfint(v);
    p_CFDictSetValue(d, ks, vn);
    CFRelease(ks);
    CFRelease(vn);
}

static void dict_set_bool(CFMutableDictionaryRef d, const char *k, int b) {
    CFStringRef ks = cfstr(k);
    p_CFDictSetValue(d, ks, b ? p_kTrue : p_kFalse);
    CFRelease(ks);
}

static void dict_set_obj(CFMutableDictionaryRef d, const char *k, CFTypeRef obj) {
    CFStringRef ks = cfstr(k);
    p_CFDictSetValue(d, ks, obj);
    CFRelease(ks);
}

typedef struct __attribute__((packed)) {
    uint16_t assetIndex;
    uint16_t audioPreSilence;
    uint16_t hapticPreSilence;
    uint16_t postSilence;
    uint16_t hapticSampleCount;
    int16_t  hapticSamples[1024];
    uint16_t audioSampleCount;
    int16_t  audioSamples[1024];
} AppleMaggieAssetBuffer;

static int load_wav_pcm16(const char *path, int16_t *dst, size_t max_bytes,
                          uint16_t *out_samples, uint32_t *out_rate) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    uint8_t buf[8192];
    ssize_t n = read(fd, buf, sizeof buf);
    close(fd);
    if (n < 44 || memcmp(buf, "RIFF", 4) != 0 || memcmp(buf + 8, "WAVE", 4) != 0)
        return -2;
    uint32_t rate = 48000;
    size_t pos = 12;
    while (pos + 8 <= (size_t)n) {
        uint32_t csz = (uint32_t)buf[pos + 4] | ((uint32_t)buf[pos + 5] << 8) |
                       ((uint32_t)buf[pos + 6] << 16) | ((uint32_t)buf[pos + 7] << 24);
        if (csz > (size_t)n - pos - 8) break;
        if (memcmp(buf + pos, "fmt ", 4) == 0 && csz >= 16) {
            rate = (uint32_t)buf[pos + 12] | ((uint32_t)buf[pos + 13] << 8) |
                   ((uint32_t)buf[pos + 14] << 16) | ((uint32_t)buf[pos + 15] << 24);
        } else if (memcmp(buf + pos, "data", 4) == 0) {
            size_t copy = csz > max_bytes ? max_bytes : csz;
            copy &= ~1u;
            memcpy(dst, buf + pos + 8, copy);
            *out_samples = (uint16_t)(copy / 2);
            *out_rate = rate;
            return 0;
        }
        pos += 8 + csz + (csz & 1);
    }
    return -3;
}

static int upload_maggie_slot(io_connect_t conn, AppleMaggieAssetBuffer *shm, uint16_t slot,
                              const char *haptic_wav, const char *audio_wav,
                              double audio_pre_s, double haptic_pre_s, double post_s,
                              int boost_pct) {
    memset(shm, 0, sizeof(*shm));
    shm->assetIndex = slot;
    uint32_t hrate = 48000, arate = 48000;
    uint16_t hsamp = 0, asamp = 0;
    int rh = load_wav_pcm16(haptic_wav, shm->hapticSamples, sizeof(shm->hapticSamples), &hsamp, &hrate);
    int ra = load_wav_pcm16(audio_wav, shm->audioSamples, sizeof(shm->audioSamples), &asamp, &arate);
    if (rh != 0 || ra != 0 || !hsamp || !asamp) {
        printf("skeuse_homebtn: WAV load failed slot=%u rh=%d ra=%d (%s, %s)\n",
               slot, rh, ra, haptic_wav, audio_wav);
        return -1;
    }
    if (boost_pct != 100) {
        for (uint16_t i = 0; i < hsamp; i++) {
            int32_t v = ((int32_t)shm->hapticSamples[i] * boost_pct) / 100;
            if (v > 32767) v = 32767;
            if (v < -32768) v = -32768;
            shm->hapticSamples[i] = (int16_t)v;
        }
        for (uint16_t i = 0; i < asamp; i++) {
            int32_t v = ((int32_t)shm->audioSamples[i] * boost_pct) / 100;
            if (v > 32767) v = 32767;
            if (v < -32768) v = -32768;
            shm->audioSamples[i] = (int16_t)v;
        }
    }
    shm->hapticSampleCount = hsamp;
    shm->audioSampleCount  = asamp;
    shm->audioPreSilence   = (uint16_t)(audio_pre_s * (double)arate + 0.5);
    shm->hapticPreSilence  = (uint16_t)(haptic_pre_s * (double)hrate + 0.5);
    shm->postSilence       = (uint16_t)(post_s * (double)hrate + 0.5);

    IOReturn kr = IOConnectCallStructMethod(conn, 0, NULL, 0, NULL, NULL);
    printf("skeuse_homebtn: Maggie upload slot=%u boost=%d%% haptic=%u@%u audio=%u@%u pre=(%u,%u,%u) -> 0x%x\n",
           slot, boost_pct, hsamp, hrate, asamp, arate,
           shm->audioPreSilence, shm->hapticPreSilence, shm->postSilence, (unsigned)kr);
    return kr == 0 ? 0 : -1;
}

static int setup_maggie_haptics(int variant, int boost_pct) {
    io_service_t svc = 0;
    for (int i = 0; i < 15; i++) {
        svc = IOServiceGetMatchingService(0, IOServiceMatching("AppleMaggie"));
        if (svc) break;
        usleep(300000);
    }
    if (!svc) {
        printf("skeuse_homebtn: AppleMaggie not found (continuing without Taptic click)\n");
        return -1;
    }
    io_connect_t conn = 0;
    IOReturn kr = IOServiceOpen(svc, mach_task_self_, 0, &conn);
    IOObjectRelease(svc);
    if (kr != 0 || !conn) {
        printf("skeuse_homebtn: IOServiceOpen(AppleMaggie) failed 0x%x\n", (unsigned)kr);
        return -1;
    }
    uint64_t shmAddr = 0, shmSize = 0;
    kr = p_IOConnectMapMemory64(conn, 0, mach_task_self_, &shmAddr, &shmSize, 1 );
    if (kr != 0 || !shmAddr || shmSize < sizeof(AppleMaggieAssetBuffer)) {
        printf("skeuse_homebtn: IOConnectMapMemory64(AppleMaggie) failed 0x%x addr=0x%llx sz=0x%llx\n",
               (unsigned)kr, shmAddr, shmSize);
        IOServiceClose(conn);
        return -1;
    }
    uint64_t maxAssets = 0;
    uint32_t outCnt = 1;
    kr = IOConnectCallScalarMethod(conn, 1, NULL, 0, &maxAssets, &outCnt);
    printf("skeuse_homebtn: AppleMaggie open conn=0x%x shm=0x%llx(0x%llx) maxAssets=%llu (rc=0x%x)\n",
           conn, shmAddr, shmSize, maxAssets, (unsigned)kr);

    const char *vdir = (variant == 1) ? "Variant1" : (variant == 2) ? "Variant2" : "Variant3";
    double audio_pre = (variant == 1) ? 0.002083 : (variant == 2) ? 0.003 : 0.001979;
    static const char *const slot_names[4] = {
        "SingleClick.Normal",
        "SingleClick.Soft",
        "SecondClick.Normal",
        "SecondClick.Soft",
    };

    AppleMaggieAssetBuffer *shm = (AppleMaggieAssetBuffer *)(uintptr_t)shmAddr;
    int loaded = 0;
    for (uint16_t s = 0; s < 4 && s < maxAssets; s++) {
        char hpath[256], apath[256];
        snprintf(hpath, sizeof hpath, "/private/var/db/skeuse-d10-camera/ButtonHaptics/%s.%s/Down-Haptic.wav", vdir, slot_names[s]);
        snprintf(apath, sizeof apath, "/private/var/db/skeuse-d10-camera/ButtonHaptics/%s.%s/Down-Audio.wav", vdir, slot_names[s]);
        if (upload_maggie_slot(conn, shm, s, hpath, apath, audio_pre, 0.0046875, 0.0046875, boost_pct) == 0) {
            loaded++;
        }
    }
    IOServiceClose(conn);
    return (loaded > 0) ? loaded : -1;
}

static int configure_spu_button(int feel, int loaded_slots, int enable_multi) {
    io_service_t svc = 0;
    for (int i = 0; i < 30; i++) {
        svc = IOServiceGetMatchingService(0, IOServiceMatching("AppleSPUButtonDriver"));
        if (svc) break;
        usleep(500000);
    }
    if (!svc) {
        printf("skeuse_homebtn: AppleSPUButtonDriver not found!\n");
        return -1;
    }

    CFMutableDictionaryRef globalInner = p_CFDictCreate(kCFAllocatorDefault, 0, p_kDictKeyCB, p_kDictValCB);
    dict_set_int(globalInner, "d8B9I0dIYi", feel);
    CFMutableDictionaryRef globalProp = p_CFDictCreate(kCFAllocatorDefault, 0, p_kDictKeyCB, p_kDictValCB);
    dict_set_obj(globalProp, "NkU9jTn9GH", globalInner);
    IOReturn kr1 = p_IORegSetCFProps(svc, globalProp);
    CFRelease(globalInner);
    CFRelease(globalProp);
    printf("skeuse_homebtn: AppleSPUButtonDriver NkU9jTn9GH(feel=%d) -> 0x%x\n", feel, (unsigned)kr1);

    CFMutableArrayRef arr = p_CFArrayCreate(kCFAllocatorDefault, 0, p_kArrayCB);
    for (int st = 0; st <= 15; st++) {
        int want_enabled = (st <= 1) || (enable_multi && ((st >= 2 && st <= 5) || st == 15));
        if (!want_enabled) {
            CFMutableDictionaryRef d = p_CFDictCreate(kCFAllocatorDefault, 0, p_kDictKeyCB, p_kDictValCB);
            dict_set_int(d, "iYLTnP7TEZ", st);
            dict_set_bool(d, "8XBPeRQeoz", 0);
            p_CFArrayAppend(arr, d);
            CFRelease(d);
            continue;
        }
        int is_up = (st == 1 || st == 3 || st == 5);
        int is_dbl = (st >= 2 && st <= 5);
        int32_t gain = is_up ? 0x8000 : 0x10000;
        for (int spd = 0; spd <= 2; spd++) {
            int slot = -1;
            if (loaded_slots >= 4) {
                slot = is_dbl ? ((spd == 0) ? 3 : 2) : ((spd == 0) ? 1 : 0);
            } else if (loaded_slots >= 1) {
                slot = 0;
            }
            CFMutableDictionaryRef d = p_CFDictCreate(kCFAllocatorDefault, 0, p_kDictKeyCB, p_kDictValCB);
            dict_set_int(d, "iYLTnP7TEZ", st);
            dict_set_bool(d, "8XBPeRQeoz", 1);
            dict_set_int(d, "2TnRrTjloU", spd);
            dict_set_int(d, "qKkWDIrWn6", slot);
            if (slot >= 0) dict_set_int(d, "tK9R7TDQGG", gain);
            p_CFArrayAppend(arr, d);
            CFRelease(d);
        }
    }

    CFMutableDictionaryRef stateProp = p_CFDictCreate(kCFAllocatorDefault, 0, p_kDictKeyCB, p_kDictValCB);
    dict_set_obj(stateProp, "IR5G7lVt2s", arr);
    IOReturn kr2 = p_IORegSetCFProps(svc, stateProp);
    CFRelease(arr);
    CFRelease(stateProp);
    IOObjectRelease(svc);
    printf("skeuse_homebtn: AppleSPUButtonDriver IR5G7lVt2s(slots=%d multi=%d) -> 0x%x\n",
           loaded_slots, enable_multi, (unsigned)kr2);
    return (kr1 == 0 && kr2 == 0) ? 0 : -1;
}

/* trigger 1-3 = iOS's BRGlobalConfigForceFeelKey 0-2: how hard the button must be pressed before it clicks. iOS 10's
   backboardd always uses the click style's own value (style 3 = firmest), which makes a strong click also a late one. */
static int apply_click(int option, int boost_pct, int trigger, int enable_multi) {
    int feel = trigger - 1;
    int variant = option;
    int loaded = setup_maggie_haptics(variant, boost_pct);
    if (loaded != 4) return 1;
    int rc = configure_spu_button(feel, loaded, enable_multi);
    printf("skeuse_homebtn: done (option=%d feel=%d variant=%d boost=%d%% multi=%d slots=%d rc=%d)\n",
           option, feel, variant, boost_pct, enable_multi, loaded, rc);
    return rc == 0 ? 0 : 1;
}

/* Settings page wins over the job's arguments */
static void read_click(int def_option, int def_boost, int *option, int *boost_pct, int *trigger) {
    const void *prefs = plus_prefs_load(PLUS_PREFS_PATH);
    *option = plus_prefs_int(prefs, "homeClickStyle", def_option, 1, 3);
    *boost_pct = plus_prefs_int(prefs, "homeClickStrength", def_boost, 25, 100);
    *trigger = plus_prefs_int(prefs, "homeClickTrigger", 1, 1, 3);
    if (prefs) CFRelease(prefs);
}

/* Settings' screen size (canvas.h) is read when backboardd and the apps start, so a change restarts backboardd, which
   takes SpringBoard and the apps with it. Called with the size last seen; returns the one now in force. */
static int read_canvas(void) {
    const void *prefs = plus_prefs_load(PLUS_PREFS_PATH);
    int c = plus_prefs_int(prefs, "canvas", 0, 0, 2);
    if (prefs) CFRelease(prefs);
    return c;
}
static int check_canvas(int old) {
    int c = read_canvas();
    if (c == old) return old;
    usleep(1500000);                              /* the user may still be choosing */
    if (read_canvas() != c) return old;           /* looked at again on the next round */
    int (*spawn)(int *, const char *, const void *, const void *, char *const [], char *const []) = dlsym(RTLD_DEFAULT, "posix_spawn");
    int (*wait_)(int, int *, int) = dlsym(RTLD_DEFAULT, "waitpid");
    char *argv[] = { "launchctl", "stop", "com.apple.backboardd", NULL }, *env[] = { "PATH=/usr/bin:/bin:/usr/sbin:/sbin", NULL };
    int pid = 0, status = 0, r = spawn ? spawn(&pid, "/bin/launchctl", NULL, NULL, argv, env) : -1;
    if (r == 0 && wait_) wait_(pid, &status, 0);
    printf("skeuse_homebtn: screen size %d -> %d, restarting the display (%d, %d)\n", old, c, r, status);
    return c;
}

/* usage: skeuse_homebtn [style 1-3] [strength 25-100] [multi 0/1] [watch]
   watch: stay resident and re-apply when Settings changes the values. Settings posts PLUS_PREFS_CHANGED; the 3 s
   timeout re-reads the file anyway, so a missed notification only delays the change. */
int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("skeuse_homebtn: start\n");
    if (!resolve_syms()) {
        printf("skeuse_homebtn: failed to resolve CF/IOKit symbols\n");
        return 1;
    }
    int def_option = 3, def_boost = 100, enable_multi = 0;
    if (argc > 1) {
        int o = atoi(argv[1]);
        if (o >= 1 && o <= 3) def_option = o;
    }
    if (argc > 2) {
        int b = atoi(argv[2]);
        if (b >= 25 && b <= 100) def_boost = b;
    }
    if (argc > 3) enable_multi = atoi(argv[3]) ? 1 : 0;
    int watch = argc > 4 && !strcmp(argv[4], "watch");

    int option, boost_pct, trigger;
    read_click(def_option, def_boost, &option, &boost_pct, &trigger);
    if (apply_click(option, boost_pct, trigger, enable_multi)) return 1;
    if (!watch) return 0;

    int nfd = -1, token = 0;
    unsigned (*reg)(const char *, int *, int, int *) = dlsym(RTLD_DEFAULT, "notify_register_file_descriptor");
    if (!reg || reg(PLUS_PREFS_CHANGED, &nfd, 0, &token)) nfd = -1;
    printf("skeuse_homebtn: watching Settings (notify %s)\n", nfd >= 0 ? "on" : "unavailable, checking every 3 s only");
    int canvas = read_canvas();
    for (;;) {
        struct pollfd pfd = { nfd, POLLIN, 0 };
        if (poll(&pfd, nfd >= 0 ? 1 : 0, 3000) > 0) {
            int t;
            if (read(nfd, &t, sizeof t) <= 0) nfd = -1;
            usleep(300000);                       /* let Settings finish writing the file */
        }
        canvas = check_canvas(canvas);
        int o, b, t;
        read_click(def_option, def_boost, &o, &b, &t);
        if (o == option && b == boost_pct && t == trigger) continue;
        if (apply_click(o, b, t, enable_multi) == 0) { option = o; boost_pct = b; trigger = t; }
    }
}
