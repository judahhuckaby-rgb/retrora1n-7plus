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

#import <Foundation/Foundation.h>

// Talks to skeuse_touchidd over /var/run/skeuse_touchid.sock (newline-terminated text).
@interface SKTouchIDClient : NSObject
@property (nonatomic, copy) void (^onLine)(NSString *line);
@property (nonatomic, copy) void (^onDisconnect)(void);
@property (nonatomic, readonly) BOOL connected;
- (BOOL)connect;
- (void)send:(NSString *)command;
- (void)close;
// Blocking one-shot request: sends the command and collects reply lines until one starts with
// a prefix in `endPrefixes` (or the timeout passes). Opens its own short-lived connection.
+ (NSArray *)request:(NSString *)command until:(NSArray *)endPrefixes timeout:(double)seconds;
@end
