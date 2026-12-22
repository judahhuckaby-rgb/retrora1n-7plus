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

// The Touch ID page, opened from Settings > iPhone 7 Plus. PreferenceLoader only opens pages that live in a preference
// bundle, so the row in plus_settings.plist carries the id SKTOUCHID and the page is made here.
#import "SKPreferences.h"
#import "SKEnrollController.h"
#import "../common/SKTouchIDClient.h"
#import <objc/runtime.h>

static BOOL SKPasscodeOn(void) {
    Class c = NSClassFromString(@"MCProfileConnection");
    id m = c ? [c performSelector:@selector(sharedConnection)] : nil;
    return [m respondsToSelector:@selector(isPasscodeSet)] && ((BOOL (*)(id, SEL))[m methodForSelector:@selector(isPasscodeSet)])(m, @selector(isPasscodeSet));
}
static NSArray *SKFingers(BOOL *ok) {   // [{uuid, name}]
    NSArray *lines = [SKTouchIDClient request:@"LIST" until:[NSArray arrayWithObjects:@"END", @"ERR", nil] timeout:3];
    if (ok) *ok = lines != nil && [lines containsObject:@"END"];
    NSMutableArray *out = [NSMutableArray array];
    for (NSString *l in lines) {
        if (![l hasPrefix:@"ID "]) continue;
        NSArray *p = [[l substringFromIndex:3] componentsSeparatedByString:@"\t"];
        NSString *name = p.count > 1 && [[p objectAtIndex:1] length] ? [p objectAtIndex:1] : @"Fingerprint";
        [out addObject:[NSDictionary dictionaryWithObjectsAndKeys:[p objectAtIndex:0], @"uuid", name, @"name", nil]];
    }
    return out;
}
static NSString *SKNextName(void) {
    NSMutableSet *used = [NSMutableSet set];
    for (NSDictionary *f in SKFingers(NULL)) [used addObject:[f objectForKey:@"name"]];
    for (int i = 1; ; i++) { NSString *n = [NSString stringWithFormat:@"Finger %d", i]; if (![used containsObject:n]) return n; }
}

// ---------- one fingerprint: rename / delete ----------
@interface SKFingerDetailController : PSListController <UIActionSheetDelegate>
@end
@implementation SKFingerDetailController
- (NSString *)uuid { return [[self specifier] propertyForKey:@"uuid"]; }
- (id)specifiers {
    if (!_specifiers) {
        NSMutableArray *s = [NSMutableArray array];
        [s addObject:[PSSpecifier groupSpecifierWithName:nil]];
        [s addObject:[PSSpecifier preferenceSpecifierNamed:@"Name" target:self set:@selector(setName:specifier:)
                                                       get:@selector(nameForSpecifier:) detail:nil cell:PSEditTextCell edit:nil]];
        [s addObject:[PSSpecifier groupSpecifierWithName:nil]];
        PSSpecifier *del = [PSSpecifier preferenceSpecifierNamed:@"Delete Fingerprint" target:self set:nil get:nil detail:nil cell:PSButtonCell edit:nil];
        del->action = @selector(deleteTapped:);
        [s addObject:del];
        _specifiers = [s retain];
        self.title = [[self specifier] name];
    }
    return _specifiers;
}
- (id)nameForSpecifier:(PSSpecifier *)s { return [[self specifier] name]; }
- (void)setName:(NSString *)n specifier:(PSSpecifier *)s {
    n = [n stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (!n.length) return;
    [SKTouchIDClient request:[NSString stringWithFormat:@"RENAME %@ %@", [self uuid], n] until:[NSArray arrayWithObject:@"RENAMED"] timeout:3];
    [[self specifier] setName:n];
    self.title = n;
}
- (void)deleteTapped:(PSSpecifier *)s {
    UIActionSheet *a = [[[UIActionSheet alloc] initWithTitle:nil delegate:self cancelButtonTitle:@"Cancel"
                                      destructiveButtonTitle:@"Delete Fingerprint" otherButtonTitles:nil] autorelease];
    [a showInView:self.view];
}
- (void)actionSheet:(UIActionSheet *)a clickedButtonAtIndex:(NSInteger)i {
    if (i != a.destructiveButtonIndex) return;
    [SKTouchIDClient request:[NSString stringWithFormat:@"DELETE %@", [self uuid]] until:[NSArray arrayWithObject:@"DELETED"] timeout:3];
    [self.navigationController popViewControllerAnimated:YES];
}
@end

// ---------- the page ----------
@interface SKTouchIDListController : PSListController
@end
@implementation SKTouchIDListController
- (id)specifiers {
    if (_specifiers) return _specifiers;
    BOOL ok = NO;
    NSArray *fingers = SKFingers(&ok);
    NSMutableArray *s = [NSMutableArray array];
    [s addObject:[PSSpecifier groupSpecifierWithName:@"Use Touch ID For:"]];
    PSSpecifier *unlock = [PSSpecifier preferenceSpecifierNamed:@"iPhone Unlock" target:self set:@selector(setPreferenceValue:specifier:)
                                                            get:@selector(readPreferenceValue:) detail:nil cell:PSSwitchCell edit:nil];
    [unlock setProperty:@"com.skeuse.plus" forKey:@"defaults"];
    [unlock setProperty:@"touchIDUnlock" forKey:@"key"];
    [unlock setProperty:[NSNumber numberWithBool:YES] forKey:@"default"];
    [unlock setProperty:@"com.skeuse.plus/changed" forKey:@"PostNotification"];
    [s addObject:unlock];

    PSSpecifier *g = [PSSpecifier groupSpecifierWithName:@"Fingerprints"];
    [g setProperty:(!ok ? @"Touch ID isn't responding right now. Try again in a minute."
                        : @"Rest a finger on the Home button while the Lock screen is showing to unlock your iPhone.") forKey:@"footerText"];
    [s addObject:g];
    for (NSDictionary *f in fingers) {
        PSSpecifier *row = [PSSpecifier preferenceSpecifierNamed:[f objectForKey:@"name"] target:self set:nil get:nil
                                                          detail:[SKFingerDetailController class] cell:PSLinkCell edit:nil];
        [row setProperty:[f objectForKey:@"uuid"] forKey:@"uuid"];
        [s addObject:row];
    }
    if (ok && fingers.count < 5) {
        PSSpecifier *add = [PSSpecifier preferenceSpecifierNamed:@"Add a Fingerprint\u2026" target:self set:nil get:nil detail:nil cell:PSButtonCell edit:nil];
        add->action = @selector(addFinger:);
        [s addObject:add];
    }
    _specifiers = [s retain];
    self.title = @"Touch ID";
    return _specifiers;
}
- (void)viewWillAppear:(BOOL)animated { [super viewWillAppear:animated]; [self reloadSpecifiers]; }
- (void)addFinger:(PSSpecifier *)s {
    if (SKPasscodeOn()) {   // the SEP refuses to enroll without proof of the passcode, which isn't passed on yet
        [[[[UIAlertView alloc] initWithTitle:@"Turn Off Your Passcode First"
                                     message:@"A fingerprint can only be added while the passcode is off, in General > Passcode Lock."
                                    delegate:nil cancelButtonTitle:@"OK" otherButtonTitles:nil] autorelease] show];
        return;
    }
    SKEnrollController *e = [[[SKEnrollController alloc] init] autorelease];
    e.fingerName = SKNextName();
    __block SKTouchIDListController *me = self;
    e.onFinish = ^(BOOL enrolled) { [me reloadSpecifiers]; };
    UINavigationController *nav = [[[UINavigationController alloc] initWithRootViewController:e] autorelease];
    [self presentViewController:nav animated:YES completion:nil];
}
@end

@interface PSListController (SK)
- (id)controllerForSpecifier:(PSSpecifier *)s;
- (void)setRootController:(id)c;
- (void)setParentController:(id)c;
- (id)rootController;
@end
static id (*o_controller)(id, SEL, id);
static id hk_controller(PSListController *self, SEL _cmd, PSSpecifier *s) {
    if (![[s propertyForKey:@"id"] isEqual:@"SKTOUCHID"]) return o_controller(self, _cmd, s);
    SKTouchIDListController *c = [[[SKTouchIDListController alloc] init] autorelease];
    [c setRootController:[self rootController]];
    [c setParentController:self];
    [c setSpecifier:s];
    return c;
}
__attribute__((constructor)) static void init(void) {
    Method m = class_getInstanceMethod(objc_getClass("PSListController"), @selector(controllerForSpecifier:));
    if (m) o_controller = (id (*)(id, SEL, id))method_setImplementation(m, (IMP)hk_controller);
}
