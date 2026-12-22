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

#import "SKFingerprintView.h"

typedef struct { int layer; CGPathRef path; } SKRidge;
static SKRidge *gRidges; static int gCount, gInner; static CGSize gBox;

static void SKLoadRidges(void) {
    if (gRidges) return;
    // generated at build time from BiometricKitUI's artwork in the iOS 10 firmware (tools/touchid/build_touchid.sh)
    NSString *txt = [NSString stringWithContentsOfFile:@"/usr/share/skeuse/touchid_ridges.txt" encoding:NSUTF8StringEncoding error:NULL];
    NSArray *lines = [txt componentsSeparatedByString:@"\n"];
    if (lines.count < 2) { gRidges = calloc(1, sizeof *gRidges); return; }
    NSArray *wh = [[lines objectAtIndex:0] componentsSeparatedByString:@" "];
    gBox = CGSizeMake([[wh objectAtIndex:0] floatValue], [[wh objectAtIndex:1] floatValue]);
    gRidges = calloc(lines.count, sizeof *gRidges);
    for (NSUInteger i = 1; i < lines.count; i++) {
        NSArray *f = [[lines objectAtIndex:i] componentsSeparatedByString:@" "];
        if (f.count < 9) continue;
        CGMutablePathRef p = CGPathCreateMutable();
        CGPathMoveToPoint(p, NULL, [[f objectAtIndex:1] floatValue], [[f objectAtIndex:2] floatValue]);
        for (NSUInteger k = 3; k + 5 < f.count; k += 6)
            CGPathAddCurveToPoint(p, NULL, [[f objectAtIndex:k] floatValue], [[f objectAtIndex:k+1] floatValue],
                                  [[f objectAtIndex:k+2] floatValue], [[f objectAtIndex:k+3] floatValue],
                                  [[f objectAtIndex:k+4] floatValue], [[f objectAtIndex:k+5] floatValue]);
        int layer = [[f objectAtIndex:0] intValue];
        gRidges[gCount].layer = layer; gRidges[gCount].path = p; gCount++;
        if (layer == 0) gInner++;
    }
}

@implementation SKFingerprintView
@synthesize progress = _progress, edgesPhase = _edgesPhase, complete = _complete, pulsing = _pulsing;
@synthesize ridgeColor = _ridgeColor, litColor = _litColor;

- (id)initWithFrame:(CGRect)f {
    if ((self = [super initWithFrame:f])) {
        self.opaque = NO;
        self.contentMode = UIViewContentModeRedraw;
        _ridgeColor = [[UIColor colorWithRed:0.62 green:0.64 blue:0.68 alpha:1] retain];
        _litColor = [[UIColor colorWithRed:1.0 green:0.18 blue:0.33 alpha:1] retain];
        SKLoadRidges();
    }
    return self;
}
- (void)dealloc { [_ridgeColor release]; [_litColor release]; [super dealloc]; }
- (void)setProgress:(CGFloat)p { _progress = p < 0 ? 0 : p > 1 ? 1 : p; [self setNeedsDisplay]; }
- (void)setEdgesPhase:(BOOL)e { _edgesPhase = e; _progress = 0; [self setNeedsDisplay]; }
- (void)setComplete:(BOOL)c { _complete = c; [self setNeedsDisplay]; }
- (void)setPulsing:(BOOL)p {
    if (p == _pulsing) return;
    _pulsing = p;
    [UIView animateWithDuration:0.18 animations:^{ self.transform = p ? CGAffineTransformMakeScale(0.96, 0.96) : CGAffineTransformIdentity; }];
}

- (void)drawRect:(CGRect)rect {
    if (!gCount) return;
    CGContextRef c = UIGraphicsGetCurrentContext();
    CGSize sz = self.bounds.size;
    // In phase 1 the glyph is just the inner print, sized to fill the view; phase 2 shrinks it so the ring fits.
    BOOL showEdges = _edgesPhase || _complete;
    CGRect inner = CGRectNull;
    if (!showEdges) for (int i = 0; i < gCount; i++) if (gRidges[i].layer == 0) inner = CGRectUnion(inner, CGPathGetBoundingBox(gRidges[i].path));
    CGRect box = showEdges ? CGRectMake(0, 0, gBox.width, gBox.height) : CGRectInset(inner, -4, -4);
    CGFloat s = MIN(sz.width / box.size.width, sz.height / box.size.height);
    CGContextTranslateCTM(c, (sz.width - box.size.width * s) / 2, (sz.height - box.size.height * s) / 2);
    CGContextScaleCTM(c, s, s);
    CGContextTranslateCTM(c, -box.origin.x, -box.origin.y);
    CGContextSetLineCap(c, kCGLineCapRound);
    CGContextSetLineWidth(c, 2.0 / s + 1.4);     // ~2pt on screen regardless of size

    int litInner = _complete || _edgesPhase ? gInner : (int)lround(_progress * gInner);
    int litEdge = _complete ? gCount - gInner : _edgesPhase ? (int)lround(_progress * (gCount - gInner)) : 0;
    int ni = 0, ne = 0;
    for (int i = 0; i < gCount; i++) {
        BOOL lit;
        if (gRidges[i].layer == 0) lit = ni++ < litInner;
        else { if (!showEdges) continue; lit = ne++ < litEdge; }
        CGContextSetStrokeColorWithColor(c, (lit ? _litColor : _ridgeColor).CGColor);
        CGContextAddPath(c, gRidges[i].path);
        CGContextStrokePath(c);
    }
}
@end
