#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef const void *Ref;
typedef uint32_t Port;
extern Port mach_task_self_;
extern Ref CFStringCreateWithCString(Ref, const char *, unsigned);
extern int CFStringGetCString(Ref, char *, long, unsigned);
extern void CFRelease(Ref);
extern long CFArrayGetCount(Ref);
extern Ref CFArrayGetValueAtIndex(Ref, long);
extern Ref CFDictionaryGetValue(Ref, Ref);
extern unsigned CFGetTypeID(Ref), CFArrayGetTypeID(void), CFDictionaryGetTypeID(void),
    CFStringGetTypeID(void);
extern Ref IOServiceMatching(const char *);
extern Port IOIteratorNext(Port);
extern Ref IORegistryEntryCreateCFProperty(Port, Ref, Ref, unsigned);
extern int IOObjectRelease(Port), IOServiceOpen(Port, Port, unsigned, Port *), IOServiceClose(Port);
extern int IOConnectCallStructMethod(Port, unsigned, const void *, size_t, void *, size_t *);
extern int mach_port_allocate(Port, int, Port *);
extern int mach_msg(void *, unsigned, unsigned, unsigned, Port, unsigned, Port);
static int (*services)(Port, Ref, Port *);
static int (*notify)(Port, unsigned, Port, uintptr_t);
static unsigned (*numberType)(void);
static int (*number)(Ref, int, void *);

static int supported(void) {
    int (*query)(const char *, void *, size_t *, void *, size_t) =
        dlsym(RTLD_DEFAULT, "sysctlbyname");
    char model[48] = {0}, version[48] = {0};
    size_t m = sizeof model, v = sizeof version;
    services = dlsym(RTLD_DEFAULT, "IOServiceGetMatchingServices");
    notify = dlsym(RTLD_DEFAULT, "IOConnectSetNotificationPort");
    numberType = dlsym(RTLD_DEFAULT, "CFNumberGetTypeID");
    number = dlsym(RTLD_DEFAULT, "CFNumberGetValue");
    return query && services && notify && numberType && number &&
           !query("hw.machine", model, &m, NULL, 0) &&
           (!strcmp(model, "iPhone9,1") || !strcmp(model, "iPhone9,3") ||
            !strcmp(model, "iPhone9,2") || !strcmp(model, "iPhone9,4")) &&
           !query("kern.osrelease", version, &v, NULL, 0) && !strcmp(version, "16.3.0");
}

static Ref property(Port device, const char *name) {
    Ref key = CFStringCreateWithCString(NULL, name, 0x08000100);
    if (!key)
        return NULL;
    Ref val = IORegistryEntryCreateCFProperty(device, key, NULL, 0);
    CFRelease(key);
    return val;
}
static int matches(Port device, const char *key, const char *expect) {
    Ref val = property(device, key);
    char buf[64];
    if (!val)
        return 0;
    int ok = CFGetTypeID(val) == CFStringGetTypeID() &&
             CFStringGetCString(val, buf, sizeof buf, 0x08000100) && !strcmp(buf, expect);
    CFRelease(val);
    return ok;
}
static Port speaker(void) {
    Port it = 0, dev = 0;
    if (services(0, IOServiceMatching("AppleEmbeddedAudioDevice"), &it))
        return 0;
    while ((dev = IOIteratorNext(it)) && !matches(dev, "device UID", "Speaker"))
        IOObjectRelease(dev);
    IOObjectRelease(it);
    return dev;
}
static Ref lookup(Ref dict, const char *name) {
    if (!dict || CFGetTypeID(dict) != CFDictionaryGetTypeID())
        return NULL;
    Ref key = CFStringCreateWithCString(NULL, name, 0x08000100);
    if (!key)
        return NULL;
    Ref v = CFDictionaryGetValue(dict, key);
    CFRelease(key);
    return v;
}
static int channels(Port dev, const char *key) {
    Ref streams = property(dev, key);
    if (!streams)
        return 0;
    int n = 0;
    if (CFGetTypeID(streams) == CFArrayGetTypeID() && CFArrayGetCount(streams) == 1) {
        Ref fmt = lookup(CFArrayGetValueAtIndex(streams, 0), "current format");
        Ref value = lookup(fmt, "channels per frame");
        if (!value || CFGetTypeID(value) != numberType() || !number(value, 3, &n))
            n = 0;
    }
    CFRelease(streams);
    return n;
}

static int configure(Port dev, int stereo) {
    const uint32_t pair[] = {432, 'BotS', 'TopS'};
    const uint32_t feedback[] = {369, 'spV0', 'spI0', 'spV1', 'spI1', 'sPD1'};
    Port conn = 0, port = 0;
    if (IOServiceOpen(dev, mach_task_self_, 0, &conn))
        return 0;
    int ok = 0;
    uint32_t out[16];
    size_t size = sizeof out;
    if (mach_port_allocate(mach_task_self_, 1, &port) || notify(conn, 0, port, 0))
        goto done;
    if (IOConnectCallStructMethod(conn, 8, stereo ? pair : feedback,
                                  stereo ? sizeof pair : sizeof feedback, out, &size))
        goto done;
    for (int i = 0; i < 6 && !ok; i++) {
        uint32_t msg[128] = {0};
        if (mach_msg(msg, 2 | 0x100, 0, sizeof msg, port, 180, 0))
            break;
        unsigned count = msg[7];
        if (!count || count > 3 || msg[1] < 32 + 32 * count || msg[1] > 136)
            break;
        for (unsigned j = 0; j < count && !ok; j++) {
            uint32_t *event = msg + 8 + 8 * j;
            if (event[1] == 'conf')
                ok = !IOConnectCallStructMethod(conn, 3, event, 32, NULL, NULL);
        }
    }
done:
    notify(conn, 0, 0, 0);
    IOServiceClose(conn);
    int (*destroy)(Port, Port) = dlsym(RTLD_DEFAULT, "mach_port_destroy");
    if (port && destroy)
        destroy(mach_task_self_, port);
    return ok;
}
static int prepare(int inspect) {
    if (!supported())
        return 2;
    for (int i = 0; i < 24; i++) {
        Port dev = speaker();
        if (dev) {
            int out = channels(dev, "output streams"), in = channels(dev, "input streams");
            int idle = matches(dev, "current state", "off");
            printf("D10 speaker %d/%d idle=%d\n", out, in, idle);
            if (inspect || (out == 2 && in == 5)) {
                IOObjectRelease(dev);
                return out == 2 && in == 5 ? 0 : 3;
            }
            if (out && in && idle) {
                if (!((out == 1 && in == 2) || (out == 2 && in == 4)) ||
                    !configure(dev, out == 1)) {
                    IOObjectRelease(dev);
                    return 4;
                }
            }
            IOObjectRelease(dev);
        }
        usleep(250000);
    }
    return 5;
}
int main(int argc, char **argv) {
    if (argc != 2)
        return 1;
    if (!strcmp(argv[1], "status"))
        return prepare(1);
    if (strcmp(argv[1], "/usr/sbin/mediaserverd"))
        return 1;
    prepare(0);
    execv(argv[1], argv + 1);
    return 127;
}
