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

// Settings > iPhone 7 Plus > Experimental, and the Touch ID page inside it. PreferenceLoader only opens pages that live in
// a preference bundle, so the row in plus_settings.plist carries the id SKEXPERIMENTAL and the pages are made here.
#import "SKPreferences.h"
#import "SKEnrollController.h"
#import "../common/SKTouchIDClient.h"
#import <objc/runtime.h>
#include <dlfcn.h>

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
                                     message:@"A fingerprint can only be added while the passcode is off, in Experimental > Passcode Lock."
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
// ---------- Experimental: what can break apps or keep the phone from starting ----------
@interface SKExperimentalController : PSListController
@end
@implementation SKExperimentalController
- (id)specifiers {
    if (_specifiers) return _specifiers;
    NSArray *items = [NSArray arrayWithObjects:
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSGroupCell", @"cell", @"Screen Space", @"label",
            @"More room makes everything smaller so more fits. Some apps may not fit or may look wrong. The screen goes black for a few seconds while it changes.", @"footerText", nil],
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSSegmentCell", @"cell", @"com.skeuse.plus", @"defaults", @"canvas", @"key", [NSNumber numberWithInt:0], @"default",
            @"com.skeuse.plus/changed", @"PostNotification",
            [NSArray arrayWithObjects:[NSNumber numberWithInt:0], [NSNumber numberWithInt:1], [NSNumber numberWithInt:2], nil], @"validValues",
            [NSArray arrayWithObjects:@"Standard", @"More", @"Most", nil], @"validTitles", nil],
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSGroupCell", @"cell",
            @"Unlock with your fingerprint. Some apps may not work right with it.", @"footerText", nil],
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSLinkCell", @"cell", @"Touch ID", @"label", @"SKTOUCHID", @"id", nil],
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSGroupCell", @"cell",
            @"Warning: a passcode can cause a boot loop. Turn it off before you restart or shut down, and don't let the battery run out while it's on.", @"footerText", nil],
        // General's own Passcode Lock row: DevicePINPane asks for the passcode before PasscodeLockController opens
        [NSDictionary dictionaryWithObjectsAndKeys:@"PSLinkListCell", @"cell", @"Passcode Lock", @"label", @"PasscodeLockController", @"detail",
            @"DevicePINController", @"customControllerClass", @"DevicePINPane", @"pane", @"passcodeLockEnabled:", @"get", [NSNumber numberWithInt:0], @"mode",
            @"SKPASSCODE", @"id", nil], nil];
    NSArray *(*parse)(NSDictionary *, id, id, NSString *, NSBundle *, NSString **, NSString **, id, NSMutableArray **) = dlsym(RTLD_DEFAULT, "SpecifiersFromPlist");
    NSArray *s = parse ? parse([NSDictionary dictionaryWithObject:items forKey:@"items"], nil, self, @"General", [NSBundle mainBundle], NULL, NULL, self, NULL) : nil;
    _specifiers = [(s ?: [NSArray array]) retain];
    self.title = @"Experimental";
    return _specifiers;
}
- (id)passcodeLockEnabled:(PSSpecifier *)s { return SKPasscodeOn() ? @"On" : @"Off"; }
- (void)viewWillAppear:(BOOL)animated { [super viewWillAppear:animated]; [self reloadSpecifiers]; }
@end

// General loses its Passcode Lock row to the page above.
static id (*o_general)(id, SEL);
static id hk_general(PSListController *self, SEL _cmd) {
    NSArray *all = o_general(self, _cmd);
    Class lock = objc_getClass("PasscodeLockController");
    Ivar iv = class_getInstanceVariable([PSListController class], "_specifiers");
    NSArray **slot = iv ? (NSArray **)((char *)self + ivar_getOffset(iv)) : NULL;
    if (!lock || !slot || *slot != all) return all;
    NSMutableArray *kept = [NSMutableArray array];
    for (PSSpecifier *s in all) if (s->detailControllerClass != lock) [kept addObject:s];
    if (kept.count != all.count) { [*slot release]; *slot = [kept copy]; }
    return *slot;
}

static id (*o_controller)(id, SEL, id);
static id hk_controller(PSListController *self, SEL _cmd, PSSpecifier *s) {
    id which = [s propertyForKey:@"id"];
    Class page = [which isEqual:@"SKTOUCHID"] ? [SKTouchIDListController class] : [which isEqual:@"SKEXPERIMENTAL"] ? [SKExperimentalController class] : Nil;
    if (!page) return o_controller(self, _cmd, s);
    PSListController *c = [[[page alloc] init] autorelease];
    [c setRootController:[self rootController]];
    [c setParentController:self];
    [c setSpecifier:s];
    return c;
}
__attribute__((constructor)) static void init(void) {
    Method m = class_getInstanceMethod(objc_getClass("PSListController"), @selector(controllerForSpecifier:));
    if (m) o_controller = (id (*)(id, SEL, id))method_setImplementation(m, (IMP)hk_controller);
    Class g = objc_getClass("GeneralController");
    Method gm = g ? class_getInstanceMethod(g, @selector(specifiers)) : NULL;
    if (gm) {   // on General alone, never on a class it inherits from
        o_general = (id (*)(id, SEL))method_getImplementation(gm);
        if (!class_addMethod(g, @selector(specifiers), (IMP)hk_general, method_getTypeEncoding(gm)))
            method_setImplementation(gm, (IMP)hk_general);
    }
}
