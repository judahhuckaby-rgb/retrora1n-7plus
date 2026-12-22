#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <dlfcn.h>
#include <unistd.h>
#include <syslog.h>
#include "canvas.h"

struct mach_header;
extern uint32_t _dyld_image_count(void);
extern const struct mach_header *_dyld_get_image_header(uint32_t i);
extern const char *_dyld_get_image_name(uint32_t i);
extern void _dyld_register_func_for_add_image(void (*f)(const struct mach_header *, intptr_t));

#define OFF_PATH          "/private/var/tmp/skeuse_no_dispscale"
#define LOG_PATH          "/private/var/tmp/skeuse_disp_scale.log"   /* written only if this file already exists */
#define CONF_PATH         "/private/var/tmp/skeuse_disp_scale.conf"  /* optional "W H": destination size to scale to */
#define DUMP_TRIGGER      "/private/var/tmp/skeuse_dump_frame"       /* if present: save the next swapped surface once */

#define FN_GETSIZE        0x34fdf0c9u
#define FN_SWAPLAYER      0x34fdf111u

#define QC_NAME           "/System/Library/Frameworks/QuartzCore.framework/QuartzCore"
#define QC_TEXT           0x32d2c000u
#define QC_GETSIZE_PTR    0x39794db4u
#define QC_SWAPLAYER_PTR  0x39794e0cu

#define MG_NAME           "/usr/lib/libMobileGestalt.dylib"
#define MG_TEXT           0x38715000u
#define MG_GETSIZE_PTR    0x3ad74054u

#define MT_NAME           "/System/Library/Frameworks/MediaToolbox.framework/MediaToolbox"
#define MT_TEXT           0x3218d000u
#define MT_GETSIZE_PTR    0x396a2740u
#define MT_SWAPLAYER_PTR  0x396a2778u

#define CEL_NAME          "/System/Library/PrivateFrameworks/Celestial.framework/Celestial"
#define CEL_TEXT          0x33de1000u
#define CEL_GETSIZE_PTR   0x39ce8918u
#define CEL_SWAPLAYER_PTR 0x39ce8940u

/* what iOS 6 is told: 640x1136 unless Settings (or a trial) picks a bigger canvas, see canvas.h */
static float g_canvas_w = 640.0f, g_canvas_h = 1136.0f;
#define LOGICAL_W         (g_canvas_w)
#define LOGICAL_H         (g_canvas_h)
/* Physical framebuffer sizes this scaler takes over: iPhone 7 (750x1334) and iPhone 7 Plus (1080x1920 panel, or the
   1242x2208 canvas if IOMobileFramebuffer reports that). All are ~16:9 like the 640x1136 iOS 6 layout. */
static const float k_panels[][2] = { { 750.0f, 1334.0f }, { 1080.0f, 1920.0f }, { 1242.0f, 2208.0f } };
static volatile float g_phys_w, g_phys_h;   /* the size this phone's framebuffer reported (0 until seen) */
static float g_ovr_w, g_ovr_h;              /* CONF_PATH override (0 = none) */
#define PHYS_W            (g_ovr_w > 0.0f ? g_ovr_w : g_phys_w)
#define PHYS_H            (g_ovr_h > 0.0f ? g_ovr_h : g_phys_h)
#define SCALE_X           (PHYS_W / LOGICAL_W)
#define SCALE_Y           (PHYS_H / LOGICAL_H)

typedef int (*imfb_getsize_fn)(void *fb, float *sz);
typedef int (*imfb_swaplayer_fn)(void *fb, int layer, void *surf,
                                 uint32_t s0, uint32_t s1, uint32_t s2, uint32_t s3,
                                 uint32_t d0, uint32_t d1, uint32_t d2, uint32_t d3,
                                 uint32_t flags);

static imfb_getsize_fn   g_real_getsize;
static imfb_swaplayer_fn g_real_swaplayer;
static int (*g_vm_protect)(unsigned, uint32_t, uint32_t, int, int);
static unsigned *g_task_self;
static volatile uint32_t g_hooked_mask;

static void *volatile g_scaled_fb[4];

/* debug log: touch LOG_PATH, restart backboardd, read it. Bounded so it can't fill the disk. */
#ifdef DISP_SCALE_DEBUG
static int g_logfd = -2;
static volatile int g_lognum;
static void dlog(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void dlog(const char *fmt, ...) {
    if (g_logfd == -2) {
        int (*open_)(const char *, int, ...) = (int (*)(const char *, int, ...))dlsym(RTLD_DEFAULT, "open");
        g_logfd = open_ ? open_(LOG_PATH, 0x0001 | 0x0008 /* O_WRONLY|O_APPEND */) : -1;
    }
    if (g_logfd < 0 || g_lognum > 400) return;
    g_lognum++;
    char buf[320];
    int (*vsnprintf_)(char *, unsigned long, const char *, __builtin_va_list) =
        (int (*)(char *, unsigned long, const char *, __builtin_va_list))dlsym(RTLD_DEFAULT, "vsnprintf");
    const char *(*getprogname_)(void) = (const char *(*)(void))dlsym(RTLD_DEFAULT, "getprogname");
    if (!vsnprintf_) return;
    int n = 0;
    if (getprogname_) {
        const char *me = getprogname_();
        while (me && *me && n < 40) buf[n++] = *me++;
        buf[n++] = ':'; buf[n++] = ' ';
    }
    __builtin_va_list ap; __builtin_va_start(ap, fmt);
    int m = vsnprintf_(buf + n, sizeof buf - n - 1, fmt, ap);
    __builtin_va_end(ap);
    if (m < 0) return;
    n += m < (int)(sizeof buf - n - 1) ? m : (int)(sizeof buf - n - 2);
    buf[n++] = '\n';
    write(g_logfd, buf, n);
}
#else
#define dlog(...) ((void)0)
#endif

static inline int is_d10_phys_size(float w, float h) {
    for (unsigned i = 0; i < sizeof k_panels / sizeof k_panels[0]; i++) {
        if (w > k_panels[i][0] - 1.0f && w < k_panels[i][0] + 1.0f &&
            h > k_panels[i][1] - 1.0f && h < k_panels[i][1] + 1.0f) {
            g_phys_w = k_panels[i][0];
            g_phys_h = k_panels[i][1];
            return 1;
        }
    }
    return 0;
}

static inline void remember_scaled_fb(void *fb) {
    for (int i = 0; i < 4; i++) {
        if (g_scaled_fb[i] == fb) return;
        if (!g_scaled_fb[i]) { g_scaled_fb[i] = fb; return; }
    }
    g_scaled_fb[0] = fb;
}

static inline int should_scale_fb(void *fb) {
    if (!fb) return 0;
    for (int i = 0; i < 4; i++) {
        if (g_scaled_fb[i] == fb) return 1;
    }

    if (g_real_getsize) {
        float sz[2] = { 0.0f, 0.0f };
        if (g_real_getsize(fb, sz) == 0 && is_d10_phys_size(sz[0], sz[1])) {
            remember_scaled_fb(fb);
            return 1;
        }
    }
    return 0;
}

static inline float u2f(uint32_t u) { union { uint32_t u; float f; } v; v.u = u; return v.f; }
static inline uint32_t f2u(float f) { union { uint32_t u; float f; } v; v.f = f; return v.u; }

static int w_getsize(void *fb, float *sz) {
    int r = g_real_getsize(fb, sz);
    if (sz) dlog("getsize fb=%p rc=%d real=%.0fx%.0f", fb, r, sz[0], sz[1]);
    if (r == 0 && sz && is_d10_phys_size(sz[0], sz[1])) {
        remember_scaled_fb(fb);
        sz[0] = LOGICAL_W;
        sz[1] = LOGICAL_H;
    }
    return r;
}

#ifdef DISP_SCALE_DEBUG
static void dump_surface(void *surf) {
    static int done;                      /* once per process, even if DUMP_TRIGGER can't be deleted (sticky /var/tmp) */
    if (done) return;
    int (*access_)(const char *, int) = (int (*)(const char *, int))dlsym(RTLD_DEFAULT, "access");
    if (!access_ || access_(DUMP_TRIGGER, 0) != 0) return;
    int (*unlink_)(const char *) = (int (*)(const char *))dlsym(RTLD_DEFAULT, "unlink");
    done = 1;
    if (unlink_) unlink_(DUMP_TRIGGER);
    void *h = dlopen("/System/Library/PrivateFrameworks/IOSurface.framework/IOSurface", 1);
    if (!h) { dlog("dump: no IOSurface"); return; }
    int (*lock)(void *, uint32_t, uint32_t *) = (int (*)(void *, uint32_t, uint32_t *))dlsym(h, "IOSurfaceLock");
    int (*unlock)(void *, uint32_t, uint32_t *) = (int (*)(void *, uint32_t, uint32_t *))dlsym(h, "IOSurfaceUnlock");
    void *(*base)(void *) = (void *(*)(void *))dlsym(h, "IOSurfaceGetBaseAddress");
    size_t (*bpr)(void *) = (size_t (*)(void *))dlsym(h, "IOSurfaceGetBytesPerRow");
    size_t (*wid)(void *) = (size_t (*)(void *))dlsym(h, "IOSurfaceGetWidth");
    size_t (*hei)(void *) = (size_t (*)(void *))dlsym(h, "IOSurfaceGetHeight");
    uint32_t (*fmt)(void *) = (uint32_t (*)(void *))dlsym(h, "IOSurfaceGetPixelFormat");
    if (!lock || !unlock || !base || !bpr || !wid || !hei) { dlog("dump: missing IOSurface symbols"); return; }
    if (lock(surf, 1, 0)) { dlog("dump: lock failed"); return; }
    size_t w = wid(surf), hh = hei(surf), stride = bpr(surf);
    char path[128];
    int (*snprintf_)(char *, unsigned long, const char *, ...) = (int (*)(char *, unsigned long, const char *, ...))dlsym(RTLD_DEFAULT, "snprintf");
    int (*open_)(const char *, int, ...) = (int (*)(const char *, int, ...))dlsym(RTLD_DEFAULT, "open");
    snprintf_(path, sizeof path, "/private/var/tmp/frame_%zux%zu_%zu_%08x.raw", w, hh, stride, fmt ? fmt(surf) : 0);
    int fd = open_(path, 0x0001 | 0x0200 | 0x0400, 0644);   /* O_WRONLY|O_CREAT|O_TRUNC */
    if (fd >= 0) { write(fd, base(surf), stride * hh); close(fd); }
    unlock(surf, 1, 0);
    dlog("dump: %s (fd=%d)", path, fd);
}
#endif

static int w_swaplayer(void *fb, int layer, void *surf,
                       uint32_t s0, uint32_t s1, uint32_t s2, uint32_t s3,
                       uint32_t d0, uint32_t d1, uint32_t d2, uint32_t d3,
                       uint32_t flags) {
    dlog("swap fb=%p layer=%d surf=%p src=(%.1f,%.1f %.1fx%.1f) dst=(%.1f,%.1f %.1fx%.1f) flags=0x%x phys=%.0fx%.0f",
         fb, layer, surf, u2f(s0), u2f(s1), u2f(s2), u2f(s3), u2f(d0), u2f(d1), u2f(d2), u2f(d3), flags, g_phys_w, g_phys_h);
#ifdef DISP_SCALE_DEBUG
    if (surf && layer == 0) dump_surface(surf);
#endif
    if (surf && should_scale_fb(fb) && g_phys_w > 0.0f) {
        float dx = u2f(d0), dy = u2f(d1), dw = u2f(d2), dh = u2f(d3);
        if (dw > 0.0f && dh > 0.0f) {
            dx *= SCALE_X;
            dy *= SCALE_Y;
            dw *= SCALE_X;
            dh *= SCALE_Y;

            if (dx < 0.5f && dx > -0.5f && dw > PHYS_W - 1.0f && dw < PHYS_W + 1.0f) { dx = 0.0f; dw = PHYS_W; }
            if (dy < 0.5f && dy > -0.5f && dh > PHYS_H - 1.0f && dh < PHYS_H + 1.0f) { dy = 0.0f; dh = PHYS_H; }
            d0 = f2u(dx); d1 = f2u(dy); d2 = f2u(dw); d3 = f2u(dh);
            dlog("  -> dst=(%.1f,%.1f %.1fx%.1f)", dx, dy, dw, dh);
        }
    }
    return g_real_swaplayer(fb, layer, surf, s0, s1, s2, s3, d0, d1, d2, d3, flags);
}

static int patch_slot(uint32_t ptr_va, uint32_t expect_fn_va, uint32_t slide, void *replacement, void **saved_out) {
    void **slot = (void **)(uintptr_t)(ptr_va + slide);
    uint32_t cur = (uint32_t)(uintptr_t)*slot;
    dlog("slot %#x+%#x: cur=%#x expect=%#x", ptr_va, slide, cur, expect_fn_va + slide);
    if (cur == (uint32_t)(uintptr_t)replacement) return 1;
    if (cur != expect_fn_va + slide) return 0;
    if (g_vm_protect(*g_task_self, (ptr_va + slide) & ~0xfffu, 0x1000, 0, 3 )) return 0;
    if (saved_out && !*saved_out) *saved_out = *slot;
    *slot = replacement;
    return 1;
}

static void try_hook_image(const char *nm, const struct mach_header *mh) {
    if (!nm || !mh) return;
    if (!strcmp(nm, QC_NAME) && !(g_hooked_mask & 1)) {
        uint32_t slide = (uint32_t)(uintptr_t)mh - QC_TEXT;
        int a = patch_slot(QC_GETSIZE_PTR, FN_GETSIZE, slide, (void *)w_getsize, (void **)&g_real_getsize);
        int b = patch_slot(QC_SWAPLAYER_PTR, FN_SWAPLAYER, slide, (void *)w_swaplayer, (void **)&g_real_swaplayer);
        if (a || b) g_hooked_mask |= 1;
    } else if (!strcmp(nm, MG_NAME) && !(g_hooked_mask & 2)) {
        uint32_t slide = (uint32_t)(uintptr_t)mh - MG_TEXT;
        if (patch_slot(MG_GETSIZE_PTR, FN_GETSIZE, slide, (void *)w_getsize, (void **)&g_real_getsize))
            g_hooked_mask |= 2;
    } else if (!strcmp(nm, MT_NAME) && !(g_hooked_mask & 4)) {
        uint32_t slide = (uint32_t)(uintptr_t)mh - MT_TEXT;
        int a = patch_slot(MT_GETSIZE_PTR, FN_GETSIZE, slide, (void *)w_getsize, (void **)&g_real_getsize);
        int b = patch_slot(MT_SWAPLAYER_PTR, FN_SWAPLAYER, slide, (void *)w_swaplayer, (void **)&g_real_swaplayer);
        if (a || b) g_hooked_mask |= 4;
    } else if (!strcmp(nm, CEL_NAME) && !(g_hooked_mask & 8)) {
        uint32_t slide = (uint32_t)(uintptr_t)mh - CEL_TEXT;
        int a = patch_slot(CEL_GETSIZE_PTR, FN_GETSIZE, slide, (void *)w_getsize, (void **)&g_real_getsize);
        int b = patch_slot(CEL_SWAPLAYER_PTR, FN_SWAPLAYER, slide, (void *)w_swaplayer, (void **)&g_real_swaplayer);
        if (a || b) g_hooked_mask |= 8;
    }
}

static void on_add_image(const struct mach_header *mh, intptr_t slide) {
    (void)slide;
    for (uint32_t i = 0, n = _dyld_image_count(); i < n; i++) {
        if (_dyld_get_image_header(i) == mh) {
            try_hook_image(_dyld_get_image_name(i), mh);
            break;
        }
    }
}

__attribute__((constructor))
static void skeuse_disp_scale_init(void) {
    int (*open_)(const char *, int, ...) = (int (*)(const char *, int, ...))dlsym(RTLD_DEFAULT, "open");
    if (!open_) return;
    int fd = open_(OFF_PATH, 0);
    if (fd >= 0) { close(fd); return; }

    g_vm_protect = (int (*)(unsigned, uint32_t, uint32_t, int, int))dlsym(RTLD_DEFAULT, "vm_protect");
    g_task_self = (unsigned *)dlsym(RTLD_DEFAULT, "mach_task_self_");
    if (!g_vm_protect || !g_task_self) return;

    {   /* optional override: CONF_PATH holds "W H" (e.g. "640 1136" = no enlargement) */
        int cfd = open_(CONF_PATH, 0);
        if (cfd >= 0) {
            char cb[32] = {0};
            long n = read(cfd, cb, sizeof cb - 1);
            close(cfd);
            int w = 0, h = 0, i = 0;
            while (i < n && cb[i] >= '0' && cb[i] <= '9') w = w * 10 + (cb[i++] - '0');
            while (i < n && (cb[i] < '0' || cb[i] > '9')) i++;
            while (i < n && cb[i] >= '0' && cb[i] <= '9') h = h * 10 + (cb[i++] - '0');
            if (w > 0 && h > 0) { g_ovr_w = (float)w; g_ovr_h = (float)h; }
            dlog("conf override %dx%d", w, h);
        }
    }
    canvas_size(&g_canvas_w, &g_canvas_h);
    _dyld_register_func_for_add_image(on_add_image);

    const char *(*getprogname_)(void) = (const char *(*)(void))dlsym(RTLD_DEFAULT, "getprogname");
    const char *me = getprogname_ ? getprogname_() : "?";
    if (g_hooked_mask && (!strcmp(me, "backboardd") || !strcmp(me, "SpringBoard"))) {
        syslog(LOG_NOTICE, "skeuse_disp_scale[%s]: active mask=0x%x (%.0fx%.0f -> panel size as reported)", me, g_hooked_mask, g_canvas_w, g_canvas_h);
    }
}
