/* SkeuseForce.dylib (every UIKit process): on com.skeuse.plus/force, finish the long-press timers of the finger that is
   down in this app. Hooks nothing; an app with no active touch does nothing. */
#include <dlfcn.h>
#include <stdint.h>
#include <string.h>
#include "plus_prefs.h"

typedef void *id; typedef void *SEL;
static SEL (*S)(const char *);
static id (*C)(const char *);
static void *M;
#define SEND(ret, obj, sel, types, ...) (((ret (*) types)M)(obj, S(sel), ##__VA_ARGS__))
#define GET(obj, sel)  SEND(id, obj, sel, (id, SEL))
#define NUM(obj, sel)  SEND(int, obj, sel, (id, SEL))
#define DO(obj, sel)   SEND(void, obj, sel, (id, SEL))
#define ISA(obj, cls)  ((cls) && (SEND(int, obj, "isKindOfClass:", (id, SEL, id), cls) & 0xff))
#define RESPONDS(obj, sel) (SEND(int, obj, "respondsToSelector:", (id, SEL, SEL), S(sel)) & 0xff)
#define AT(arr, i)     SEND(id, arr, "objectAtIndex:", (id, SEL, unsigned), i)

static int press_touch(id touch) {
    int phase = NUM(touch, "phase"), done = 0;
    if (phase == 3 || phase == 4) return 0;                       /* ended, cancelled */
    id lp = C("UILongPressGestureRecognizer"), icon = C("SBIconView");
    id grs = GET(GET(touch, "gestureRecognizers"), "copy");       /* firing one can change the list */
    for (int i = 0, n = grs ? NUM(grs, "count") : 0; i < n; i++) {
        id g = AT(grs, i);
        if (!ISA(g, lp) || NUM(g, "state") != 0 || !(NUM(g, "isEnabled") & 0xff) || NUM(g, "numberOfTapsRequired") != 0) continue;
        DO(g, "clearTimer");
        SEND(void, g, "enoughTimeElapsed:", (id, SEL, id), NULL);
        if (NUM(g, "state") != 0) done = 1;
    }
    if (grs) DO(grs, "release");
    id v = GET(touch, "view");
    for (int depth = 0; icon && v && depth < 12; depth++, v = GET(v, "superview")) {
        if (!ISA(v, icon)) continue;
        id (*ivar)(id, const char *, void **) = dlsym(RTLD_DEFAULT, "object_getInstanceVariable");
        void *timer = NULL;
        if (ivar) ivar(v, "_longPressTimer", &timer);
        if (timer && RESPONDS(v, "longPressTimerFired")) { DO(v, "longPressTimerFired"); done = 1; }
        break;
    }
    return done;
}

static void on_force(const void *center, void *obs, const void *name, const void *obj, const void *info) {
    (void)center; (void)obs; (void)name; (void)obj; (void)info;
    id cls = C("UIApplication"), app = cls ? GET(cls, "sharedApplication") : NULL;
    if (!app || !RESPONDS(app, "_touchesEvent")) return;
    id ev = GET(app, "_touchesEvent"), set = ev ? GET(ev, "allTouches") : NULL, all = set ? GET(set, "allObjects") : NULL;
    int hit = 0;
    for (int i = 0, n = all ? NUM(all, "count") : 0; i < n; i++) hit |= press_touch(AT(all, i));
    unsigned (*post)(const char *) = dlsym(RTLD_DEFAULT, "notify_post");
    if (hit && post) post(PLUS_FORCE_HIT);
}

__attribute__((constructor))
static void force_init(void) {
    S = dlsym(RTLD_DEFAULT, "sel_registerName"); C = dlsym(RTLD_DEFAULT, "objc_getClass"); M = dlsym(RTLD_DEFAULT, "objc_msgSend");
    const void *(*center)(void) = dlsym(RTLD_DEFAULT, "CFNotificationCenterGetDarwinNotifyCenter");
    void (*observe)(const void *, const void *, void *, const void *, const void *, int) = dlsym(RTLD_DEFAULT, "CFNotificationCenterAddObserver");
    const void *(*mkstr)(const void *, const char *, uint32_t) = dlsym(RTLD_DEFAULT, "CFStringCreateWithCString");
    if (!S || !C || !M || !center || !observe || !mkstr || !C("UIApplication")) return;
    static int me;
    observe(center(), &me, (void *)on_force, mkstr(0, PLUS_FORCE, 0x08000100u), 0, 4 /* deliver immediately */);
}
