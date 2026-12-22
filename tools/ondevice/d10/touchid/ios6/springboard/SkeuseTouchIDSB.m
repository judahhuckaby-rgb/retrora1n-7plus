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

// SpringBoard: while the lock screen is lit, skeuse_touchidd looks for a finger; a match unlocks the phone.
// Without a passcode that is all. With one, the match is made "for unlock", as on iOS 10, and SpringBoard is told what it
// is told after a correct passcode. Seen on the 7 Plus: the keybag reads unlocked (0) even while the lock screen is up, so
// here a passcode guards the lock screen, not the data; what keeps the phone shut is that only MATCH_OK gets here.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <unistd.h>
#import "../common/SKTouchIDClient.h"

static SKTouchIDClient *client;
static BOOL armed;          // MATCH_START was sent for the current lock screen
static int waitTicks;       // before talking to the helper again after it failed
static CFRunLoopTimerRef timer;

static void note(const char *fmt, ...) {   // a short log of matches and trouble
    static int lines; if (lines++ > 500) return;
    char b[256]; va_list ap; va_start(ap, fmt); int n = vsnprintf(b, sizeof b - 1, fmt, ap); va_end(ap);
    int fd = open("/private/var/tmp/skeuse_touchid.log", O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { char t[24]; time_t now = time(NULL); strftime(t, sizeof t, "%H:%M:%S ", localtime(&now)); write(fd, t, strlen(t)); b[n < 255 ? n : 254] = '\n'; write(fd, b, (n < 255 ? n : 254) + 1); close(fd); }
}
static BOOL yes(id o, SEL s) { return o && [o respondsToSelector:s] && ((BOOL (*)(id, SEL))objc_msgSend)(o, s); }
static id shared(const char *cls, SEL s) { Class c = objc_getClass(cls); return [c respondsToSelector:s] ? ((id (*)(id, SEL))objc_msgSend)(c, s) : nil; }
static id away(void) { return shared("SBAwayController", @selector(sharedAwayController)); }
static BOOL passcodeOn(void) { return yes(shared("SBDeviceLockController", @selector(sharedController)), @selector(isPasswordProtected)); }
static BOOL enabled(void) {
    NSDictionary *d = [NSDictionary dictionaryWithContentsOfFile:@"/private/var/mobile/Library/Preferences/com.skeuse.plus.plist"];
    id v = [d objectForKey:@"touchIDUnlock"];
    return v ? [v boolValue] : YES;
}
static int keybagState(void) {   // 0 unlocked, 1 locked, 2 locking, 3 no passcode
    static int (*f)(CFDictionaryRef);
    if (!f) f = dlsym(dlopen("/System/Library/PrivateFrameworks/MobileKeyBag.framework/MobileKeyBag", RTLD_LAZY), "MKBGetDeviceLockState");
    return f ? f(NULL) : -1;
}
static void unlock(int tries) {
    id ac = away();
    if (!yes(ac, @selector(isLocked))) return;
    int kb = keybagState(); BOOL pc = passcodeOn();
    if (pc && kb != 0 && kb != 3) {
        if (tries > 0) dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ unlock(tries - 1); });
        else note("matched, but the keybag is still locked (%d)", kb);
        return;
    }
    note("unlocking (passcode %d, keybag %d)", pc, kb);
    if (pc) {   // the same three steps as -attemptDeviceUnlockWithPassword:appRequested: after a correct passcode
        id dl = shared("SBDeviceLockController", @selector(sharedController));
        SEL set = @selector(_setDeviceLockState:), clear = @selector(_clearBlockedState), update = @selector(_updateDeviceLockedState);
        if ([dl respondsToSelector:set] && [dl respondsToSelector:clear] && [dl respondsToSelector:update]) {
            ((void (*)(id, SEL, int))objc_msgSend)(dl, set, 0);
            ((void (*)(id, SEL))objc_msgSend)(dl, clear);
            ((void (*)(id, SEL))objc_msgSend)(dl, update);
        }
        note("device lock after a match: %d", yes(dl, @selector(isDeviceLocked)));
    }
    ((void (*)(id, SEL, BOOL, BOOL))objc_msgSend)(ac, @selector(unlockWithSound:bypassPinLock:), YES, YES);
}
static void handleLine(NSString *line) {
    if (([line hasPrefix:@"MATCH_"] && ![line hasPrefix:@"MATCH_DETAILS"]) || [line hasPrefix:@"ERR"]) note("%s", [line UTF8String]);
    if ([line hasPrefix:@"MATCH_OK"]) unlock(10);
    else if ([line hasPrefix:@"MATCH_ARMED"] && atoi([line UTF8String] + 11)) { armed = NO; waitTicks = 10; }   // refused: no fingerprints yet, for one
}
static void tick(CFRunLoopTimerRef t, void *info) {
    id ac = away();
    BOOL locked = yes(ac, @selector(isLocked)), want = locked && !yes(ac, @selector(isDimmed));
    CFRunLoopTimerSetNextFireDate(timer, CFAbsoluteTimeGetCurrent() + (locked ? 0.3 : 1.0));
    if (waitTicks > 0) { waitTicks--; return; }
    if (want == armed) return;
    if (want && !enabled()) { waitTicks = 10; return; }
    if (!client.connected && (!want || ![client connect])) { armed = NO; waitTicks = 10; return; }
    [client send:@"MATCH_STOP"];
    if (want) [client send:passcodeOn() ? @"MATCH_START_UNLOCK" : @"MATCH_START"];
    armed = want;
}
__attribute__((constructor)) static void init(void) {
    @autoreleasepool {
        client = [[SKTouchIDClient alloc] init];
        client.onLine = ^(NSString *line) { handleLine(line); };
        client.onDisconnect = ^{ armed = NO; waitTicks = 10; };
        timer = CFRunLoopTimerCreate(NULL, CFAbsoluteTimeGetCurrent() + 3, 1.0, 0, 0, tick, NULL);
        CFRunLoopAddTimer(CFRunLoopGetMain(), timer, kCFRunLoopCommonModes);
    }
}
