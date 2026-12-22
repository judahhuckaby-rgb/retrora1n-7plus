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

// Minimal declarations of the iOS 6 Preferences.framework API used here.
#import <UIKit/UIKit.h>
typedef NS_ENUM(NSInteger, PSCellType) {
    PSGroupCell, PSLinkCell, PSLinkListCell, PSListItemCell, PSTitleValueCell, PSSliderCell, PSSwitchCell,
    PSStaticTextCell, PSEditTextCell, PSSegmentCell, PSGiantIconCell, PSGiantCell, PSSecureEditTextCell, PSButtonCell, PSEditTextViewCell
};
@interface PSSpecifier : NSObject {
@public
    id target; SEL getter; SEL setter; SEL action; Class detailControllerClass; PSCellType cellType; Class editPaneClass;
}
@property (nonatomic, retain) NSString *name;
+ (id)preferenceSpecifierNamed:(NSString *)name target:(id)target set:(SEL)set get:(SEL)get detail:(Class)detail cell:(PSCellType)cell edit:(Class)edit;
+ (id)groupSpecifierWithName:(NSString *)name;
- (id)propertyForKey:(NSString *)key;
- (void)setProperty:(id)value forKey:(NSString *)key;
@end
@interface PSViewController : UIViewController
- (PSSpecifier *)specifier;
- (void)setSpecifier:(PSSpecifier *)s;
@end
@interface PSListController : PSViewController { NSArray *_specifiers; }
- (NSArray *)specifiers;
- (void)reloadSpecifiers;
- (void)setPreferenceValue:(id)value specifier:(PSSpecifier *)s;
- (id)readPreferenceValue:(PSSpecifier *)s;
@end
