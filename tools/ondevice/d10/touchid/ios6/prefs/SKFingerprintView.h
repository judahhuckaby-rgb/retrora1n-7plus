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

#import <UIKit/UIKit.h>
// Touch ID enrollment glyph. Ridge paths come from /usr/share/skeuse/touchid_ridges.txt (converted from
// BiometricKitUI's TwoSteps.fpenroll artwork in the iOS 10.2.1 firmware).
@interface SKFingerprintView : UIView
@property (nonatomic) CGFloat progress;      // 0..1 of the current phase
@property (nonatomic) BOOL edgesPhase;       // NO: inner print only; YES: inner fully lit + edge ring filling
@property (nonatomic) BOOL complete;         // everything lit
@property (nonatomic) BOOL pulsing;          // finger on the sensor
@property (nonatomic, retain) UIColor *ridgeColor, *litColor;
@end
