/* skeuse_force: Force Touch for iOS 6 on the iPhone 7 Plus. iOS 6's MultitouchSupport already reports pressure for the
   7 Plus panel (32-bit word 12 of a contact, as float: taps < 0.9, resting finger ~1, hard press ~5). When one finger
   presses past the threshold, posts com.skeuse.plus/force; SkeuseForce.dylib in the app under the finger then ends its
   long-press timers early and answers with com.skeuse.plus/forcehit (for a haptic tap, not working yet). */
#include <stdio.h>
#include "plus_prefs.h"

typedef const void *CFTypeRef;
typedef void (*note_cb)(CFTypeRef, void *, CFTypeRef, const void *, CFTypeRef);
static unsigned (*g_post)(const char *);
static float g_threshold = 3.0f;
static int g_on = 1, g_tap, g_log;
static double g_read_at = -10;

static void read_prefs(void) {
    static const float level[] = { 2.0f, 3.0f, 4.2f };
    const void *p = plus_prefs_load(PLUS_PREFS_PATH);
    g_on = plus_prefs_bool(p, "forceTouch", 1);
    g_tap = plus_prefs_bool(p, "forceTouchTap", 0);
    g_threshold = level[plus_prefs_int(p, "forceTouchLevel", 2, 1, 3) - 1];
    void (*release)(const void *) = dlsym(RTLD_DEFAULT, "CFRelease");
    if (p && release) release(p);
}

static int on_frame(CFTypeRef dev, const uint32_t *c, int n, double t, int frame) {
    static uint32_t path = ~0u; static int hits, fired;
    (void)dev; (void)frame;
    if (n != 1 || !c || c[4] != 4 /* touching */) { path = ~0u; return 0; }
    if (c[3] != path) {
        path = c[3]; hits = 0; fired = 0;
        if (t - g_read_at > 1.0) { read_prefs(); g_read_at = t; }
    }
    if (!g_on || fired) return 0;
    float x, force;
    memcpy(&x, &c[7], 4); memcpy(&force, &c[12], 4);
    if (x < 0.04f || x > 0.96f || !(force >= g_threshold)) { hits = 0; return 0; }   /* the reading is noisy at the edges */
    if (++hits < 2) return 0;
    fired = 1;
    g_post(PLUS_FORCE);
    if (g_log < 200) { g_log++; printf("force %.2f at x=%.2f\n", (double)force, (double)x); }
    return 0;
}

/* A short vibration pattern through iOS 6's own AudioServices. Off (forceTouchTap, no Settings switch): it doesn't reach
   the Taptic Engine, which is the "Actuator" CoreAudio device here (ios6-port/tools/probes/taptest.c). */
static void on_hit(CFTypeRef center, void *obs, CFTypeRef name, const void *obj, CFTypeRef info) {
    (void)center; (void)obs; (void)name; (void)obj; (void)info;
    if (!g_tap) return;
    static void (*play)(uint32_t, CFTypeRef, CFTypeRef); static CFTypeRef pattern;
    if (!play) {
        void *at = dlopen("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox", 1);
        *(void **)&play = at ? dlsym(at, "AudioServicesPlaySystemSoundWithVibration") : NULL;
        CFTypeRef (*parse)(CFTypeRef, CFTypeRef, unsigned long, long *, CFTypeRef *) = dlsym(RTLD_DEFAULT, "CFPropertyListCreateWithData");
        CFTypeRef (*mkdata)(CFTypeRef, const uint8_t *, long) = dlsym(RTLD_DEFAULT, "CFDataCreate");
        static const char xml[] = "<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>Intensity</key><real>1</real>"
                                  "<key>VibePattern</key><array><true/><integer>20</integer></array></dict></plist>";
        CFTypeRef d = mkdata ? mkdata(NULL, (const uint8_t *)xml, sizeof xml - 1) : NULL;
        pattern = d && parse ? parse(NULL, d, 0, NULL, NULL) : NULL;
        printf("tap: play=%p pattern=%p\n", (void *)play, pattern);
    }
    if (play && pattern) play(4095 /* kSystemSoundID_Vibrate */, NULL, pattern);
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    void *cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 9);
    void *mt = dlopen("/System/Library/PrivateFrameworks/MultitouchSupport.framework/MultitouchSupport", 1);
    CFTypeRef (*list)(void) = mt ? dlsym(mt, "MTDeviceCreateList") : NULL;   /* fails (0xe00002c7) with libSkeuSECompat inserted, so the job clears DYLD_INSERT_LIBRARIES */
    long (*count)(CFTypeRef) = cf ? dlsym(cf, "CFArrayGetCount") : NULL;
    CFTypeRef (*at)(CFTypeRef, long) = cf ? dlsym(cf, "CFArrayGetValueAtIndex") : NULL;
    void (*reg)(CFTypeRef, int (*)(CFTypeRef, const uint32_t *, int, double, int)) = mt ? dlsym(mt, "MTRegisterContactFrameCallback") : NULL;
    int (*start)(CFTypeRef, int) = mt ? dlsym(mt, "MTDeviceStart") : NULL;
    CFTypeRef (*center)(void) = cf ? dlsym(cf, "CFNotificationCenterGetDarwinNotifyCenter") : NULL;
    void (*observe)(CFTypeRef, const void *, note_cb, CFTypeRef, const void *, int) = cf ? dlsym(cf, "CFNotificationCenterAddObserver") : NULL;
    CFTypeRef (*mkstr)(CFTypeRef, const char *, uint32_t) = cf ? dlsym(cf, "CFStringCreateWithCString") : NULL;
    void (*run)(void) = cf ? dlsym(cf, "CFRunLoopRun") : NULL;
    g_post = dlsym(RTLD_DEFAULT, "notify_post");
    if (!list || !count || !at || !reg || !start || !center || !observe || !mkstr || !run || !g_post) { printf("skeuse_force: missing symbols\n"); return 1; }
    read_prefs();
    CFTypeRef all = list(), dev = all && count(all) > 0 ? at(all, 0) : NULL;
    if (!dev) { printf("skeuse_force: no touchscreen yet\n"); return 1; }
    observe(center(), &g_on, on_hit, mkstr(NULL, PLUS_FORCE_HIT, 0x08000100u), NULL, 4);
    reg(dev, on_frame);
    int kr = start(dev, 0);
    printf("skeuse_force: watching pressure (start 0x%x, on=%d, threshold %.1f)\n", kr, g_on, (double)g_threshold);
    if (kr) return 1;
    run();
    return 0;
}
