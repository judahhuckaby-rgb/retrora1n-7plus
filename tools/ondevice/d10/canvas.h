#ifndef PLUS_CANVAS_H
#define PLUS_CANVAS_H
/* The screen size iOS 6 is told it has, in pixels at 2x. disp_scale stretches it to the panel; canvas_tweak.c makes apps
   lay out for it. Settings (com.skeuse.plus, key "canvas"): 0 = 640x1136 (iPhone 5), 1 = 750x1334 (iPhone 6),
   2 = 828x1472 (iPhone 6 Plus). For trials, CANVAS_TRIAL holds "INDEX BOOTSECONDS" and only counts until a restart. */
#include "plus_prefs.h"
#ifndef CANVAS_TRIAL
#define CANVAS_TRIAL "/private/var/tmp/skeuse_canvas_trial"
#endif

static void canvas_size_at(const char *prefs_path, const char *trial_path, float *w, float *h) {
    static const float px[3][2] = { { 640.0f, 1136.0f }, { 750.0f, 1334.0f }, { 828.0f, 1472.0f } };
    const void *prefs = plus_prefs_load(prefs_path);
    int i = plus_prefs_int(prefs, "canvas", 0, 0, 2);
    void (*release)(const void *) = dlsym(RTLD_DEFAULT, "CFRelease");
    if (prefs && release) release(prefs);
    int fd = open(trial_path, O_RDONLY);
    if (fd >= 0) {
        char b[40] = {0};
        long n = read(fd, b, sizeof b - 1);
        close(fd);
        int (*sysctl_)(const char *, void *, size_t *, void *, size_t) = dlsym(RTLD_DEFAULT, "sysctlbyname");
        int32_t boot[4] = {0}; size_t len = sizeof boot;
        if (n > 2 && b[0] >= '0' && b[0] <= '2' && b[1] == ' ' && sysctl_ && !sysctl_("kern.boottime", boot, &len, NULL, 0)) {
            int sec = 0;
            for (int k = 2; b[k] >= '0' && b[k] <= '9'; k++) sec = sec * 10 + (b[k] - '0');
            int d = sec - boot[0];
            if (d > -120 && d < 120) i = b[0] - '0';
        }
    }
    *w = px[i][0]; *h = px[i][1];
}
static void canvas_size(float *w, float *h) { canvas_size_at(PLUS_PREFS_PATH, CANVAS_TRIAL, w, h); }
#endif
