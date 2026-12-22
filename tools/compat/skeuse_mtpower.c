#include <string.h>
#include <unistd.h>
#include <stdint.h>
typedef const void *CFTypeRef;
typedef const void *CFStringRef;
typedef const void *CFAllocatorRef;
extern const CFTypeRef kCFBooleanTrue;
extern unsigned char CFStringGetCString(CFStringRef, char *, long, uint32_t);
extern CFTypeRef IORegistryEntryCreateCFProperty(uint32_t, CFStringRef, CFAllocatorRef, uint32_t);
extern const char *getprogname(void);

extern CFTypeRef IORegistryEntrySearchCFProperty(uint32_t, const char *, CFStringRef, CFAllocatorRef, uint32_t);
extern void *dlsym(void *, const char *);
#define RTLD_DEFAULT_ ((void *)-2)

/* iPhone 7 Plus: iBoot publishes display-scale = 3 (its @3x panel), so MobileGestalt answers main-screen-scale 3 and
   iOS 6's UIKit lays out a 213-pt-wide screen and draws everything 1.5x too big for the 640x1136 frame. iOS 6 only
   knows @2x phones: hand it 2. /private/var/tmp/skeuse_no_scalefix turns this off. */
static CFTypeRef fix_display_scale(CFStringRef k, CFTypeRef r) {
    char b[32];
    if (!r || !k || !CFStringGetCString(k, b, sizeof b, 0x08000100) || strcmp(b, "display-scale")) return r;
    if (!access("/private/var/tmp/skeuse_no_scalefix", F_OK)) return r;
    unsigned long (*getType)(CFTypeRef) = dlsym(RTLD_DEFAULT_, "CFGetTypeID");
    unsigned long (*dataType)(void) = dlsym(RTLD_DEFAULT_, "CFDataGetTypeID");
    long (*len)(CFTypeRef) = dlsym(RTLD_DEFAULT_, "CFDataGetLength");
    const uint8_t *(*bytes)(CFTypeRef) = dlsym(RTLD_DEFAULT_, "CFDataGetBytePtr");
    CFTypeRef (*create)(CFAllocatorRef, const uint8_t *, long) = dlsym(RTLD_DEFAULT_, "CFDataCreate");
    void (*release)(CFTypeRef) = dlsym(RTLD_DEFAULT_, "CFRelease");
    if (!getType || !dataType || !len || !bytes || !create || !release) return r;
    if (getType(r) != dataType() || len(r) != 4) return r;
    uint32_t v; memcpy(&v, bytes(r), 4);
    if (v <= 2) return r;
    uint32_t two = 2;
    CFTypeRef n = create(0, (const uint8_t *)&two, 4);
    if (!n) return r;
    release(r);
    return n;
}

static CFTypeRef my_IORegistryEntrySearchCFProperty(uint32_t e, const char *plane, CFStringRef k, CFAllocatorRef a, uint32_t o) {
    return fix_display_scale(k, IORegistryEntrySearchCFProperty(e, plane, k, a, o));
}
__attribute__((used)) static const struct { const void *r, *o; } _ip_scalefix_search
    __attribute__((section("__DATA,__interpose"))) = { (const void *)my_IORegistryEntrySearchCFProperty, (const void *)IORegistryEntrySearchCFProperty };

static CFTypeRef my_IORegistryEntryCreateCFProperty(uint32_t e, CFStringRef k, CFAllocatorRef a, uint32_t o) {
    CFTypeRef r = fix_display_scale(k, IORegistryEntryCreateCFProperty(e, k, a, o));
    char b[32];
    if (!r && k && CFStringGetCString(k, b, sizeof b, 0x08000100) && !strcmp(b, "DisablePowerForUILock")
        && getprogname() && !strcmp(getprogname(), "backboardd") && access("/private/var/tmp/skeuse_no_mtpower", F_OK))
        return kCFBooleanTrue;
    return r;
}
__attribute__((used)) static const struct { const void *r, *o; } _ip_mtpower
    __attribute__((section("__DATA,__interpose"))) = { (const void *)my_IORegistryEntryCreateCFProperty, (const void *)IORegistryEntryCreateCFProperty };
