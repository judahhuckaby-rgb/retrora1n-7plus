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

#import "SKEnrollController.h"
#import "SKFingerprintView.h"
#import "../common/SKTouchIDClient.h"
#include <dlfcn.h>

@interface SKEnrollController () {
    SKTouchIDClient *_client; SKFingerprintView *_print; UILabel *_title, *_body, *_hint; UIButton *_continue;
    int _scans, _waits; NSArray *_before; CGFloat _progress; BOOL _done, _edges;
}
@end

// While a finger is being scanned, a click of the Home button must not leave Settings.
static void SKHoldHomeButton(BOOL on) {
    void *sb = dlopen("/System/Library/PrivateFrameworks/SpringBoardServices.framework/SpringBoardServices", RTLD_LAZY);
    void (*f)(int) = sb ? dlsym(sb, "SBSSetInterceptsMenuButtonForever") : NULL;   // SpringBoard drops it when the app exits
    if (f) f(on);
    [UIApplication sharedApplication].idleTimerDisabled = on;
}

static void SKTick(void) {   // the keyboard's click
    void *at = dlopen("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox", RTLD_LAZY);
    void (*play)(unsigned) = at ? dlsym(at, "AudioServicesPlaySystemSound") : NULL;
    if (play) play(1104);
}

@interface SKLightBackgroundView : UIView
@end
@implementation SKLightBackgroundView
// iOS 6 Settings pinstripes, drawn with plain fills (the system pattern colour comes out black here).
- (void)drawRect:(CGRect)r {
    CGContextRef c = UIGraphicsGetCurrentContext();
    CGContextSetRGBFillColor(c, 197/255.0, 204/255.0, 212/255.0, 1);
    CGContextFillRect(c, r);
    CGContextSetRGBFillColor(c, 203/255.0, 210/255.0, 216/255.0, 1);
    for (CGFloat x = floor(r.origin.x / 7) * 7; x < CGRectGetMaxX(r); x += 7)
        CGContextFillRect(c, CGRectMake(x + 3, r.origin.y, 4, r.size.height));
}
@end

@interface SKLabel : UILabel { UIColor *_ink; }
- (void)setInk:(UIColor *)c;
@end
@implementation SKLabel
- (void)setInk:(UIColor *)c { [_ink release]; _ink = [c retain]; [self setNeedsDisplay]; }
- (void)dealloc { [_ink release]; [super dealloc]; }
- (void)drawTextInRect:(CGRect)r {
    CGContextRef c = UIGraphicsGetCurrentContext();
    CGSize sz = [self.text sizeWithFont:self.font constrainedToSize:CGSizeMake(r.size.width, r.size.height) lineBreakMode:NSLineBreakByWordWrapping];
    CGRect t = CGRectMake(r.origin.x, r.origin.y + floor((r.size.height - sz.height) / 2), r.size.width, sz.height);
    // iOS 6 engraved text: a white highlight below
    CGContextSetShadowWithColor(c, CGSizeMake(0, 1), 0, [UIColor colorWithWhite:1 alpha:0.9].CGColor);
    CGContextSetFillColorWithColor(c, (_ink ?: [UIColor blackColor]).CGColor);
    [self.text drawInRect:t withFont:self.font lineBreakMode:NSLineBreakByWordWrapping alignment:NSTextAlignmentCenter];
}
@end

static UILabel *SKEngravedLabel(CGRect f, UIFont *font, UIColor *color, int lines) {
    SKLabel *l = [[SKLabel alloc] initWithFrame:f];
    l.font = font; l.numberOfLines = lines; l.opaque = NO;
    l.backgroundColor = [UIColor clearColor];   // iOS 6 labels default to an opaque background
    [l setInk:color];
    l.autoresizingMask = UIViewAutoresizingFlexibleWidth;
    return l;
}

@implementation SKEnrollController
@synthesize fingerName = _fingerName, onFinish = _onFinish;

- (void)loadView {
    UIView *v = [[[SKLightBackgroundView alloc] initWithFrame:[[UIScreen mainScreen] applicationFrame]] autorelease];
    v.opaque = YES;
    UIColor *titleInk = [UIColor colorWithRed:0.20 green:0.23 blue:0.29 alpha:1];
    UIColor *bodyInk = [UIColor colorWithRed:0.30 green:0.34 blue:0.42 alpha:1];
    v.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    CGFloat W = v.bounds.size.width, H = v.bounds.size.height - 44;
    BOOL tall = H > 440;

    _title = SKEngravedLabel(CGRectMake(15, tall ? 26 : 14, W - 30, 30), [UIFont boldSystemFontOfSize:22], titleInk, 1);
    [v addSubview:_title];
    _body = SKEngravedLabel(CGRectMake(25, CGRectGetMaxY(_title.frame) + 4, W - 50, 40), [UIFont systemFontOfSize:15], bodyInk, 2);
    [v addSubview:_body];

    CGFloat gh = tall ? 250 : 200;
    _print = [[SKFingerprintView alloc] initWithFrame:CGRectMake((W - gh * 0.8) / 2, CGRectGetMaxY(_body.frame) + (tall ? 30 : 16), gh * 0.8, gh)];
    _print.autoresizingMask = UIViewAutoresizingFlexibleLeftMargin | UIViewAutoresizingFlexibleRightMargin;
    [v addSubview:_print];

    _hint = SKEngravedLabel(CGRectMake(15, CGRectGetMaxY(_print.frame) + 12, W - 30, 20), [UIFont boldSystemFontOfSize:14], bodyInk, 1);
    [v addSubview:_hint];

    _continue = [[UIButton buttonWithType:UIButtonTypeRoundedRect] retain];
    _continue.frame = CGRectMake(10, H - 64, W - 20, 45);
    _continue.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleTopMargin;
    [_continue setTitle:@"Continue" forState:UIControlStateNormal];
    _continue.titleLabel.font = [UIFont boldSystemFontOfSize:17];
    [_continue addTarget:self action:@selector(finishTapped) forControlEvents:UIControlEventTouchUpInside];
    _continue.hidden = YES;
    [v addSubview:_continue];

    self.view = v;
    self.title = @"Touch ID";
    self.navigationItem.leftBarButtonItem = [[[UIBarButtonItem alloc] initWithBarButtonSystemItem:UIBarButtonSystemItemCancel
                                                                                           target:self action:@selector(cancelTapped)] autorelease];
    [self showTitle:@"Place Your Finger" body:@"Rest your finger on the Home button, lift it, and rest it again. Don't click."];
}

- (void)showTitle:(NSString *)t body:(NSString *)b { _title.text = t; _body.text = b; }

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (_client) return;
    _client = [[SKTouchIDClient alloc] init];
    __block SKEnrollController *me = self;   // MRC: __block keeps the blocks from retaining self
    _client.onLine = ^(NSString *line) { [me handle:line]; };
    _client.onDisconnect = ^{ if (!me->_done) [me serviceGone]; };
    _before = [[self fingerIDs] retain];
    if (!_before || ![_client connect]) { [self failWith:@"Touch ID isn't available right now."]; return; }
    SKHoldHomeButton(YES);
    [_client send:@"ENROLL"];
}

- (NSArray *)fingerIDs {   // nil when the helper doesn't answer
    NSArray *l = [SKTouchIDClient request:@"LIST" until:[NSArray arrayWithObjects:@"END", @"ERR", nil] timeout:3];
    if (![l containsObject:@"END"]) return nil;
    NSMutableArray *ids = [NSMutableArray array];
    for (NSString *x in l) if ([x hasPrefix:@"ID "]) [ids addObject:[[[x substringFromIndex:3] componentsSeparatedByString:@"\t"] objectAtIndex:0]];
    return ids;
}
// The helper can restart just as an enrollment completes. The fingerprint is stored by then, so ask it again before giving up.
- (void)serviceGone {
    if (_done) return;
    if (_progress < 0.8) { [self failWith:@"Touch ID stopped responding. Try again."]; return; }
    _hint.text = @"Saving\u2026";
    [self performSelector:@selector(checkSaved) withObject:nil afterDelay:2];
}
- (void)checkSaved {
    if (_done) return;
    for (NSString *u in [self fingerIDs]) if (![_before containsObject:u]) { [self completeWith:u]; return; }
    if (++_waits > 20) { [self failWith:@"Touch ID stopped responding. Try again."]; return; }
    [self performSelector:@selector(checkSaved) withObject:nil afterDelay:2];
}
- (void)completeWith:(NSString *)uuid {
    _done = YES;
    SKHoldHomeButton(NO);
    if (uuid.length && _fingerName.length)
        [SKTouchIDClient request:[NSString stringWithFormat:@"RENAME %@ %@", uuid, _fingerName] until:[NSArray arrayWithObject:@"RENAMED"] timeout:3];
    _print.complete = YES; _print.pulsing = NO; _hint.text = @"";
    [self showTitle:@"Complete" body:@"Touch ID is ready. Your fingerprint can now be used to unlock your iPhone."];
    _continue.hidden = NO;
    self.navigationItem.leftBarButtonItem = nil;
    self.navigationItem.hidesBackButton = YES;
}

- (void)handle:(NSString *)line {
    NSArray *f = [line componentsSeparatedByString:@" "];
    NSString *k = [f objectAtIndex:0];
    if ([k isEqualToString:@"FINGER_ON"]) { _print.pulsing = YES; _hint.text = @""; }
    else if ([k isEqualToString:@"FINGER_OFF"]) { _print.pulsing = NO; }
    else if ([k isEqualToString:@"ENROLL_STATUS"] && f.count > 1) {
        int code = [[f objectAtIndex:1] intValue];
        if (code == 78) _hint.text = @"Rest your finger a little longer.";
        else if (code == 74) _hint.text = @"Lift your finger, then rest it again.";
        else if (code == 70) _hint.text = @"Move your finger slightly and try again.";
        else if (code == 95) { _scans++; _hint.text = @""; SKTick(); [self updateGlyph]; }   // accepted scan
    }
    else if ([k isEqualToString:@"ENROLL_PROGRESS"] && f.count > 1) {
        // iOS 10 BiometricKit on this sensor reports 0..255 (255 = template complete; seen 97, 114, 157 ... 255).
        long p = [[f objectAtIndex:1] longLongValue];
        CGFloat frac = p / 255.0;
        if (frac > _progress) _progress = frac;   // never go backwards
        [self updateGlyph];
    }
    else if ([k isEqualToString:@"ENROLL_DONE"] && f.count > 1) {
        [self completeWith:[f objectAtIndex:1]];
    }
    else if ([k isEqualToString:@"ENROLL_FAIL"]) { [self failWith:@"Fingerprint enrollment didn't finish. Try again."]; }
}

// Overall fraction: the sensor's own progress; accepted scans (~12 per enrollment here) only until it reports one.
- (void)updateGlyph {
    CGFloat f = _progress > 0 ? _progress : _scans / 12.0;
    if (f > 0.97) f = 0.97;
    if (!_edges && f >= 0.5) {
        _edges = YES; _print.edgesPhase = YES;
        [self showTitle:@"Adjust Your Grip" body:@"Now place the edges of your fingertip on the Home button."];
    }
    _print.progress = _edges ? (f - 0.5) * 2 : f * 2;
}

- (void)failWith:(NSString *)msg {
    _done = YES;
    SKHoldHomeButton(NO);
    [self showTitle:@"Not Added" body:msg];
    _hint.text = @""; _print.pulsing = NO;
    [_continue setTitle:@"OK" forState:UIControlStateNormal];
    _continue.hidden = NO;
}

- (void)finish:(BOOL)ok {
    _done = YES;
    SKHoldHomeButton(NO);
    [NSObject cancelPreviousPerformRequestsWithTarget:self];
    [_client close];
    void (^cb)(BOOL) = [[_onFinish copy] autorelease];
    [self dismissViewControllerAnimated:YES completion:^{ if (cb) cb(ok); }];
}
- (void)finishTapped { [self finish:_continue.hidden == NO && [_title.text isEqualToString:@"Complete"]]; }
- (void)cancelTapped { if (!_done) [_client send:@"CANCEL"]; [self finish:NO]; }

- (void)dealloc {
    [_client close]; [_client release];
    [_print release]; [_title release]; [_body release]; [_hint release]; [_continue release];
    [_fingerName release]; [_onFinish release]; [_before release];
    [super dealloc];
}
@end
