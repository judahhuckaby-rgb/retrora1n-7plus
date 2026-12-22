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

/* SkeuseCanvas.dylib (every UIKit process), after Skeuse's tools/skeuse_fullscreen.c for the iPhone 6s: iOS 6's UIKit only
 * knows 480 pt and 568 pt tall screens and letterboxes apps to 480 pt on anything else. With a bigger canvas (canvas.h)
 * this swizzles -[UIScreen bounds] and -[UIScreen applicationFrame] to the real size before UIApplicationMain makes the
 * window. These keep an iPhone 5 size of their own and are taught the new one:
 *   keyboard  UIKit's layouts are trees of key shapes drawn for a 320 pt (landscape 480/568) wide keyboard; the shapes'
 *             x and width are scaled when a layout is first used, so keys, touch areas and letters are all real size
 *   icons     SpringBoard spreads icons over the width but fixes 4 x 5 per page
 *   dock      its shelf picture is 320 pt wide and centred
 *   lock      the slider, the camera grabber and the passcode pad are placed for 320 pt
 * At the normal size it does nothing. Off switch: /private/var/tmp/skeuse_no_fullscreen. */
#include <dlfcn.h>
#include <stddef.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <stdint.h>
#include "canvas.h"

typedef struct { float x, y, w, h; } Rect;   /* returned through a hidden pointer on armv7s, like UIKit's CGRect */
typedef struct { float w, h; } Size;
typedef struct { float a, b, c, d, tx, ty; } Affine;
typedef void *id;

static id (*cls)(const char *), (*sel)(const char *), (*msg)(id, id, ...);
static id (*imethod)(id, id), (*cmethod)(id, id), (*setimp)(id, id);
static id (*assoc_get)(id, const void *);
static void (*assoc_set)(id, const void *, id, uintptr_t);
static ptrdiff_t (*ivar_off)(id);
static id (*ivar_get)(id, const char *);

static Rect (*msg_rect)(id, id);

static id swap(const char *c, const char *m, int is_class, void *imp) {   /* returns the old implementation */
    id k = cls(c), me = k ? (is_class ? cmethod : imethod)(k, sel(m)) : NULL;
    return me ? setimp(me, imp) : NULL;
}

static float c_w, c_h;     /* the canvas in points */
static float g_w, g_h;     /* the screen this app is told about: the canvas, or 320x568 for the ones below */

/* ---- the screen size ---- UIKit takes it from three places, and all of them have to agree or an app falls back to the
 * iPhone 5's size as soon as another screen slides in: GSMainScreenPointSize (through a pointer of UIKit's own),
 * UIScreen's _bounds, filled in by -_computeMetrics and read directly by -_applicationFrameForInterfaceOrientation:, and
 * the "classic" mark of an app that SpringBoard thinks was not made for this screen. */
static Size told_size(void) { Size s = { g_w, g_h }; return s; }
static int sw_no(id self, id cmd) { (void)self; (void)cmd; return 0; }
static void (*o_setclassic)(id, id, int);
static void sw_setclassic(id self, id cmd, int on) { (void)on; o_setclassic(self, cmd, 0); }
static void (*o_metrics)(id, id);
static void sw_metrics(id self, id cmd) {
    o_metrics(self, cmd);
    id v = ivar_get(cls("UIScreen"), "_bounds");
    if (!v || !((int)(intptr_t)msg(self, sel("_isMainScreen")) & 0xff)) return;
    Rect r = { 0, 0, g_w, g_h };
    *(Rect *)((char *)self + ivar_off(v)) = r;
}

/* ---- apps drawn for exactly one screen ---- Their artwork and numbers only fit 320x568, so they are told they have an
 * iPhone 5 and every window is enlarged to the canvas. Every window hangs in a "transform layer" that turns points into the screen's pixels; that is where the
 * enlarging goes, as iPhone apps are zoomed on an iPad. backboardd converts touches through the same layer. */
static const char *const k_fixed[] = { "/Calculator.app/", "/MobileNotes.app/", "/Weather.app/", "/Compass.app/", "/VoiceMemos.app/", "/MobileTimer.app/", "/Camera.app/" };
static Size sw_mode(id self, id cmd) { (void)self; (void)cmd; Size s = { 640.0f, 1136.0f }; return s; }   /* Camera's PLIsTallScreen wants exactly this */
static void (*o_layer)(id, id);
static void sw_layer(id self, id cmd) {
    o_layer(self, cmd);
    id v = ivar_get(cls("UIWindow"), "_transformLayer"), layer = v ? *(id *)((char *)self + ivar_off(v)) : NULL;
    if (!layer) return;
    Affine t = ((Affine (*)(id, id))msg_rect)(layer, sel("affineTransform"));      /* the 2x scale, made again each time */
    float kx = c_w / 320.0f, ky = c_h / 568.0f;
    t.a *= kx; t.b *= ky; t.c *= kx; t.d *= ky; t.tx *= kx; t.ty *= ky;
    ((void (*)(id, id, Affine))msg)(layer, sel("setAffineTransform:"), t);
}
static int replace_pointer(const char *image, void *old, void *new) {   /* in an image's own table of outside functions */
    uint32_t (*count)(void) = dlsym(RTLD_DEFAULT, "_dyld_image_count");
    const char *(*name)(uint32_t) = dlsym(RTLD_DEFAULT, "_dyld_get_image_name");
    const uint32_t *(*header)(uint32_t) = dlsym(RTLD_DEFAULT, "_dyld_get_image_header");
    intptr_t (*slide)(uint32_t) = dlsym(RTLD_DEFAULT, "_dyld_get_image_vmaddr_slide");
    int done = 0;
    if (!count || !name || !header || !slide || !old) return 0;
    for (uint32_t i = 0, n = count(); i < n; i++) {
        const char *path = name(i); size_t l = path ? strlen(path) : 0, m = strlen(image);
        if (l < m || strcmp(path + l - m, image)) continue;
        const uint32_t *h = header(i), *c = h + 7;                      /* mach_header: 7 words, then the commands */
        for (uint32_t k = 0; k < h[4]; k++, c = (const uint32_t *)((const char *)c + c[1])) {
            if (c[0] != 1) continue;                                    /* LC_SEGMENT */
            for (uint32_t j = 0; j < c[12]; j++) {
                const uint32_t *s = c + 14 + 17 * j;                    /* struct section: names, then addr, size, ..., flags */
                uint32_t type = s[14] & 0xff;
                if (type != 6 && type != 7) continue;                   /* non-lazy and lazy symbol pointers */
                void **p = (void **)(s[8] + slide(i));
                for (uint32_t q = 0; q < s[9] / 4; q++) if (p[q] == old) { p[q] = new; done++; }
            }
        }
    }
    return done;
}
static int fixed_init(const char *exe) {
    int fixed = 0;
    for (unsigned i = 0; i < sizeof k_fixed / sizeof *k_fixed; i++) if (exe && strstr(exe, k_fixed[i])) fixed = 1;
    if (!fixed) return 0;
    o_layer = (void (*)(id, id))swap("UIWindow", "_updateTransformLayer", 0, (void *)sw_layer);
    swap("UIScreenMode", "size", 0, (void *)sw_mode);
    return 1;
}

/* ---- keyboard ---- */
static const char k_done;                    /* associated-object key: this shape or layout is already scaled */
static ptrdiff_t shape_frame, shape_padded;  /* UIKBShape's m_frame and m_paddedFrame, both CGRect */
static float half(float v) { return (float)(int)(v * 2.0f + 0.5f) / 2.0f; }   /* whole pixels at 2x, for sharp key edges */

static void scale_shape(id s, float k) {
    if (assoc_get(s, &k_done)) return;       /* layouts share shapes */
    Rect *f = (Rect *)((char *)s + shape_frame), *p = (Rect *)((char *)s + shape_padded);
    float left = p->x - f->x, right = f->x + f->w - p->x - p->w, x0 = half(f->x * k), x1 = half((f->x + f->w) * k);
    int padded = p->w > 0;
    if (f->w <= 0) return;
    f->x = x0; f->w = x1 - x0;
    if (padded) { p->x = x0 + left; p->w = x1 - x0 - left - right; }   /* the gap between keys stays as it was */
    assoc_set(s, &k_done, s, 0);             /* 0: assign, not retain */
}
static void scale_tree(id t, float k, id tree, id shape, int depth) {
    if (!t || depth > 8) return;
    id kind = sel("isKindOfClass:");
    if ((int)(intptr_t)msg(t, kind, shape) & 0xff) { scale_shape(t, k); return; }
    if (!((int)(intptr_t)msg(t, kind, tree) & 0xff)) return;
    id s = msg(t, sel("shape")), subs = msg(t, sel("subtrees"));
    if (s && (int)(intptr_t)msg(s, kind, shape) & 0xff) scale_shape(s, k);
    int n = subs ? (int)(intptr_t)msg(subs, sel("count")) : 0;
    for (int i = 0; i < n; i++) scale_tree(msg(subs, sel("objectAtIndex:"), i), k, tree, shape, depth + 1);
}
static int has(id str, const char *what) {
    const char *c = str ? (const char *)msg(str, sel("UTF8String")) : NULL;
    return c && strstr(c, what);
}
static id (*o_kbname)(id, id, id);
static id sw_kbname(id self, id cmd, id name) {
    id kb = o_kbname(self, cmd, name);
    if (!kb || !has(name, "iPhone-") || assoc_get(kb, &k_done)) return kb;
    float from = has(name, "Portrait") ? 320.0f : has(name, "Caymen") ? 568.0f : has(name, "Landscape") ? 480.0f : 0;
    if (from <= 0) return kb;
    scale_tree(kb, (from == 320.0f ? c_w : c_h) / from, cls("UIKBTree"), cls("UIKBShape"), 0);
    assoc_set(kb, &k_done, kb, 0);
    return kb;
}
static Size wide(Size s) { if (s.w == 320.0f) s.w = c_w; return s; }
static Size (*o_defsize)(id, id, int), (*o_size)(id, id, int), (*o_sizetraits)(id, id, int, id);
static Size sw_defsize(id self, id cmd, int o) { return wide(o_defsize(self, cmd, o)); }
static Size sw_size(id self, id cmd, int o) { return wide(o_size(self, cmd, o)); }
static Size sw_sizetraits(id self, id cmd, int o, id t) { return wide(o_sizetraits(self, cmd, o, t)); }
static float (*o_pwidth)(id, id);
static float sw_pwidth(id self, id cmd) { float w = o_pwidth(self, cmd); return w == 320.0f ? c_w : w; }
static int (*o_orient)(id, id, Size);
static int sw_orient(id self, id cmd, Size s) { if (s.w == c_w) s.w = 320.0f; return o_orient(self, cmd, s); }

/* finished keyboard pictures are kept on disk by name, so each canvas needs names of its own */
static id sized_key(id key) {
    if (!key || !((int)(intptr_t)msg(key, sel("isKindOfClass:"), cls("NSString")) & 0xff)) return key;
    id tag = msg(cls("NSString"), sel("stringWithUTF8String:"), c_w > 400.0f ? "-w414" : "-w375");
    return (int)(intptr_t)msg(key, sel("hasSuffix:"), tag) & 0xff ? key : msg(key, sel("stringByAppendingString:"), tag);
}
static id (*o_disp)(id, id, id, id, id), (*o_dispw)(id, id, id, float, id, id), (*o_cached)(id, id, id, id), (*o_store)(id, id, id, id, id), (*o_render)(id, id, id, id, id, id);
static id sw_disp(id self, id cmd, id v, id key, id l) { return o_disp(self, cmd, v, sized_key(key), l); }
static id sw_dispw(id self, id cmd, id v, float w, id key, id l) { return o_dispw(self, cmd, v, w, sized_key(key), l); }
static id sw_cached(id self, id cmd, id key, id l) { return o_cached(self, cmd, sized_key(key), l); }
static id sw_store(id self, id cmd, id v, id key, id l) { return o_store(self, cmd, v, sized_key(key), l); }
static id sw_render(id self, id cmd, id b, id v, id key, id l) { return o_render(self, cmd, b, v, sized_key(key), l); }

static void keyboard_init(void) {
    id shape = cls("UIKBShape"), f = shape ? ivar_get(shape, "m_frame") : NULL, p = shape ? ivar_get(shape, "m_paddedFrame") : NULL;
    if (!f || !p) return;
    shape_frame = ivar_off(f); shape_padded = ivar_off(p);
    o_kbname = (void *)swap("UIKeyboardLayoutStar", "keyboardWithName:", 0, (void *)sw_kbname);
    if (!o_kbname) return;
    o_defsize = (void *)swap("UIKeyboardImpl", "defaultSizeForInterfaceOrientation:", 1, (void *)sw_defsize);
    o_size = (void *)swap("UIKeyboardImpl", "sizeForInterfaceOrientation:", 1, (void *)sw_size);
    o_sizetraits = (void *)swap("UIKeyboardImpl", "sizeForInterfaceOrientation:textInputTraits:", 1, (void *)sw_sizetraits);
    o_orient = (void *)swap("UIKeyboardImpl", "interfaceOrientationForSize:", 1, (void *)sw_orient);
    o_pwidth = (void *)swap("UIKeyboardImpl", "currentPortraitWidth", 0, (void *)sw_pwidth);
    o_disp = (void *)swap("UIKeyboardCache", "displayView:withKey:fromLayout:", 0, (void *)sw_disp);
    o_dispw = (void *)swap("UIKeyboardCache", "displayView:imageWidth:withKey:fromLayout:", 0, (void *)sw_dispw);
    o_cached = (void *)swap("UIKeyboardCache", "cachedImageForKey:fromLayout:", 0, (void *)sw_cached);
    o_store = (void *)swap("UIKeyboardCache", "cacheView:forKey:fromLayout:", 0, (void *)sw_store);
    o_render = (void *)swap("UIKeyboardCache", "renderBlock:forView:withKey:fromLayout:", 0, (void *)sw_render);
}

/* ---- SpringBoard ---- 375x667: 4 x 6 icons a page. 414x736: 5 x 7. Both keep about iOS 6's own icon spacing. */
static unsigned sw_rows(id self, id cmd, int o) { (void)self; (void)cmd; (void)o; return c_w > 400.0f ? 7 : 6; }
static unsigned sw_cols(id self, id cmd, int o) { (void)self; (void)cmd; (void)o; return c_w > 400.0f ? 5 : 4; }
static void (*o_dock)(id, id, int, double);
static void sw_dock(id self, id cmd, int o, double d) { o_dock(self, cmd, o, d); msg(self, sel("setContentMode:"), 0); }   /* 0: scale to fill */

static float (*o_wellw)(id, id);
static float sw_wellw(id self, id cmd) { return o_wellw(self, cmd) + c_w - 320.0f; }
static void (*o_setwell)(id, id, float);
static void sw_setwell(id self, id cmd, float w) { o_setwell(self, cmd, w + c_w - 320.0f); }
static id ivar(id obj, const char *c, const char *name) {
    id v = ivar_get(cls(c), name);
    return v ? *(id *)((char *)obj + ivar_off(v)) : NULL;
}
static void (*o_grab)(id, id, int);
static void sw_grab(id self, id cmd, int on) {
    o_grab(self, cmd, on);
    id v = ivar(self, "SBAwayLockBar", "_cameraGrabber");
    if (!v || assoc_get(v, &k_done)) return;
    Rect f = msg_rect(v, sel("frame"));
    f.x += c_w - 320.0f;
    ((void (*)(id, id, Rect))msg)(v, sel("setFrame:"), f);
    assoc_set(v, &k_done, v, 0);
}
/* The lock screen slides these views in by setting their transform, so the scale is added inside setTransform: itself. */
static void (*o_xform)(id, id, Affine);
static void sw_xform(id self, id cmd, Affine t) {
    float k = c_w / 320.0f;
    t.a *= k; t.b *= k; t.c *= k; t.d *= k;   /* scale first, then t */
    o_xform(self, cmd, t);
}
static void scale_class(const char *name) {
    int (*add)(id, id, void *, const char *) = dlsym(RTLD_DEFAULT, "class_addMethod");
    const char *(*types)(id) = dlsym(RTLD_DEFAULT, "method_getTypeEncoding");
    void *(*imp)(id) = dlsym(RTLD_DEFAULT, "method_getImplementation");
    id k = cls(name), m = k ? imethod(k, sel("setTransform:")) : NULL;
    if (!m || !add || !types || !imp) return;
    if (!o_xform) o_xform = (void (*)(id, id, Affine))imp(m);
    add(k, sel("setTransform:"), (void *)sw_xform, types(m));
}
/* The passcode pad is one picture with the digits in it: made bigger as a whole, so they keep their shape, from the bottom up. */
static void grow(id v, float k, float h) {
    if (!v) return;
    Rect f = msg_rect(v, sel("frame"));
    Affine a = { 1, 0, 0, 1, 0, 0 };   /* scale_class adds k */
    Size c = { (f.x + f.w / 2.0f) * k, h - (h - f.y - f.h / 2.0f) * k };   /* a CGPoint */
    ((void (*)(id, id, Affine))msg)(v, sel("setTransform:"), a);
    ((void (*)(id, id, Size))msg)(v, sel("setCenter:"), c);
}
static id (*o_pin)(id, id, int, int, int);
static id sw_pin(id self, id cmd, int style, int o, int emergency) {
    self = o_pin(self, cmd, style, o, emergency);
    if (self) {
        float h = msg_rect(self, sel("bounds")).h;
        grow(ivar(self, "SBDeviceLockView", "_entryView"), c_w / 320.0f, h);
        grow(ivar(self, "SBDeviceLockViewWithKeypad", "_keypad"), c_w / 320.0f, h);
    }
    return self;
}

/* Pictures made for the tall screen are called NAME-568h; SpringBoardUI makes the ending from the real height once and
 * keeps it. It is asked for the first time with an iPhone 5's height, or "-667h" would find nothing. */
static void (*o_launched)(id, id, id);
static void sw_launched(id self, id cmd, id app) {
    id (*suffix)(void) = (id (*)(void))dlsym(RTLD_DEFAULT, "SBFullscreenImageNameModifierSuffix");
    id screen = msg(cls("UIScreen"), sel("mainScreen")), v = ivar_get(cls("UIScreen"), "_bounds");
    if (suffix && screen && v) {
        Rect *r = (Rect *)((char *)screen + ivar_off(v)), real = *r, tall = { 0, 0, 320.0f, 568.0f };
        *r = tall; suffix(); *r = real;
    }
    o_launched(self, cmd, app);
}

static void springboard_init(void) {
    o_launched = (void (*)(id, id, id))swap("SpringBoard", "applicationDidFinishLaunching:", 0, (void *)sw_launched);
    swap("SBApplication", "isClassic", 0, (void *)sw_no);
    swap("SBIconListView", "iconRowsForInterfaceOrientation:", 1, (void *)sw_rows);
    if (c_w > 400.0f) swap("SBIconListView", "iconColumnsForInterfaceOrientation:", 1, (void *)sw_cols);
    o_dock = (void *)swap("SBDockIconListView", "_updateForOrientation:duration:", 0, (void *)sw_dock);
    o_wellw = (void *)swap("TPBottomLockBar", "defaultWellWidth", 0, (void *)sw_wellw);
    o_setwell = (void *)swap("TPBottomLockBar", "setKnobWellWidth:", 0, (void *)sw_setwell);
    o_grab = (void *)swap("SBAwayLockBar", "setShowsCameraGrabber:", 0, (void *)sw_grab);
    scale_class("SBDeviceLockEntryField"); scale_class("SBDeviceLockKeypadPhone");
    o_pin = (void *)swap("SBDeviceLockViewWithKeypadPhone", "_initWithStyle:interfaceOrientation:showsEmergencyCall:", 0, (void *)sw_pin);
}

__attribute__((constructor))
static void canvas_init(void) {
    int off = open("/private/var/tmp/skeuse_no_fullscreen", O_RDONLY);
    if (off >= 0) { close(off); return; }
    canvas_size(&c_w, &c_h);
    c_w /= 2.0f; c_h /= 2.0f;
    if (c_h <= 568.0f) return;
    const char *(*image)(uint32_t) = dlsym(RTLD_DEFAULT, "_dyld_get_image_name");
    const char *exe = image ? image(0) : NULL;
    cls = dlsym(RTLD_DEFAULT, "objc_getClass"); sel = dlsym(RTLD_DEFAULT, "sel_registerName"); msg = dlsym(RTLD_DEFAULT, "objc_msgSend");
    msg_rect = dlsym(RTLD_DEFAULT, "objc_msgSend_stret");
    imethod = dlsym(RTLD_DEFAULT, "class_getInstanceMethod"); cmethod = dlsym(RTLD_DEFAULT, "class_getClassMethod");
    setimp = dlsym(RTLD_DEFAULT, "method_setImplementation");
    assoc_get = dlsym(RTLD_DEFAULT, "objc_getAssociatedObject"); assoc_set = dlsym(RTLD_DEFAULT, "objc_setAssociatedObject");
    ivar_get = dlsym(RTLD_DEFAULT, "class_getInstanceVariable"); ivar_off = dlsym(RTLD_DEFAULT, "ivar_getOffset");
    if (!cls || !sel || !msg || !msg_rect || !imethod || !cmethod || !setimp || !assoc_get || !assoc_set || !ivar_get || !ivar_off) return;
    if (!cls("UIScreen")) return;
    int fixed = fixed_init(exe);
    g_w = fixed ? 320.0f : c_w; g_h = fixed ? 568.0f : c_h;
    replace_pointer("/UIKit.framework/UIKit", dlsym(RTLD_DEFAULT, "GSMainScreenPointSize"), (void *)told_size);
    o_metrics = (void (*)(id, id))swap("UIScreen", "_computeMetrics", 0, (void *)sw_metrics);
    o_setclassic = (void (*)(id, id, int))swap("UIApplication", "_setIsClassic:", 0, (void *)sw_setclassic);
    swap("UIApplication", "_isClassic", 0, (void *)sw_no);
    if (fixed) return;                       /* the enlarged iPhone 5 keyboard already fits */
    keyboard_init();
    if (exe && strstr(exe, "/SpringBoard.app/")) springboard_init();
}
