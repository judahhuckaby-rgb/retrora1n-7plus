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

#import "SKTouchIDClient.h"
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/time.h>
#include <unistd.h>
#include <string.h>

#define SK_SOCK "/var/run/skeuse_touchid.sock"

static int sk_connect_fd(void) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    struct sockaddr_un sa; memset(&sa, 0, sizeof sa);
    sa.sun_family = AF_UNIX; strlcpy(sa.sun_path, SK_SOCK, sizeof sa.sun_path);
    if (connect(fd, (struct sockaddr *)&sa, sizeof sa) != 0) { close(fd); return -1; }
    return fd;
}

@interface SKTouchIDClient () { int _fd; CFSocketRef _sock; CFRunLoopSourceRef _src; NSMutableData *_buf; }
- (void)readable;
@end

static void sk_cb(CFSocketRef s, CFSocketCallBackType t, CFDataRef a, const void *d, void *info) {
    [(SKTouchIDClient *)info readable];
}

@implementation SKTouchIDClient
@synthesize onLine = _onLine, onDisconnect = _onDisconnect;

- (BOOL)connected { return _fd > 0; }

- (BOOL)connect {
    if (_fd > 0) return YES;
    int fd = sk_connect_fd();
    if (fd < 0) return NO;
    _fd = fd;
    _buf = [[NSMutableData alloc] init];
    CFSocketContext ctx = {0, self, NULL, NULL, NULL};
    _sock = CFSocketCreateWithNative(NULL, fd, kCFSocketReadCallBack, sk_cb, &ctx);
    _src = CFSocketCreateRunLoopSource(NULL, _sock, 0);
    CFRunLoopAddSource(CFRunLoopGetMain(), _src, kCFRunLoopCommonModes);
    return YES;
}

- (void)readable {
    char b[1024];
    ssize_t n = read(_fd, b, sizeof b);
    if (n <= 0) {
        [self close];
        if (_onDisconnect) _onDisconnect();
        return;
    }
    [_buf appendBytes:b length:n];
    for (;;) {
        const char *p = [_buf bytes];
        const char *nl = memchr(p, '\n', [_buf length]);
        if (!nl) break;
        NSString *line = [[[NSString alloc] initWithBytes:p length:nl - p encoding:NSUTF8StringEncoding] autorelease];
        [_buf replaceBytesInRange:NSMakeRange(0, nl - p + 1) withBytes:NULL length:0];
        if (line && _onLine) _onLine(line);
    }
}

- (void)send:(NSString *)command {
    if (_fd <= 0 && ![self connect]) return;
    NSData *d = [[command stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
    write(_fd, [d bytes], [d length]);
}

- (void)close {
    if (_src) { CFRunLoopRemoveSource(CFRunLoopGetMain(), _src, kCFRunLoopCommonModes); CFRelease(_src); _src = NULL; }
    if (_sock) { CFSocketInvalidate(_sock); CFRelease(_sock); _sock = NULL; }
    if (_fd > 0) { close(_fd); _fd = 0; }
    [_buf release]; _buf = nil;
}

- (void)dealloc {
    [self close];
    [_onLine release]; [_onDisconnect release];
    [super dealloc];
}

+ (NSArray *)request:(NSString *)command until:(NSArray *)endPrefixes timeout:(double)seconds {
    NSMutableArray *lines = [NSMutableArray array];
    int fd = sk_connect_fd();
    if (fd < 0) return nil;
    struct timeval tv = { (int)seconds, (int)((seconds - (int)seconds) * 1e6) };
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    NSData *d = [[command stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
    write(fd, [d bytes], [d length]);
    NSMutableData *buf = [NSMutableData data];
    BOOL done = NO;
    while (!done) {
        char b[1024];
        ssize_t n = read(fd, b, sizeof b);
        if (n <= 0) break;
        [buf appendBytes:b length:n];
        for (;;) {
            const char *p = [buf bytes];
            const char *nl = memchr(p, '\n', [buf length]);
            if (!nl) break;
            NSString *line = [[[NSString alloc] initWithBytes:p length:nl - p encoding:NSUTF8StringEncoding] autorelease];
            [buf replaceBytesInRange:NSMakeRange(0, nl - p + 1) withBytes:NULL length:0];
            if (!line || [line hasPrefix:@"HELLO"]) continue;
            [lines addObject:line];
            for (NSString *e in endPrefixes) if ([line hasPrefix:e]) done = YES;
        }
    }
    close(fd);
    return lines;
}
@end
