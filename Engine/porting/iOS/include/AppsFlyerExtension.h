/*
   Copyright 2013 KLab Inc.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
*/
#ifndef AppsFlyerExtension_h
#define AppsFlyerExtension_h

#import <UIKit/UIKit.h>

@class SKPaymentTransaction;

// AppsFlyer attribution and in-app event tracking.
@interface AppsFlyerExtension : NSObject

@property (nonatomic, retain) NSString* appsFlyerDevKey;
@property (nonatomic, retain) NSString* appsFlyerAppId;
@property BOOL isEnable;

+ (id)sharedInstance;
- (void)registerExtension;
- (void)onContinueUserActivity:(NSUserActivity*)userActivity restorationHandler:(void (^)(NSArray*))restorationHandler;
- (void)afterDidFinishLaunchingWithOptions:(UIApplication*)application launchOptions:(NSDictionary*)launchOptions;
- (void)afterApplicationDidBecomeActive:(UIApplication*)application;
- (void)finishStoreTransaction:(SKPaymentTransaction*)transaction;
- (void)onExtensionEventRequest:(void*)data;
- (void)afterApplication:(UIApplication*)application openURL:(NSURL*)url sourceApplication:(NSString*)sourceApplication annotation:(id)annotation;
- (void)afterOpenURL:(UIApplication*)application openURL:(NSURL*)url options:(NSDictionary*)options;

@end

#endif // AppsFlyerExtension_h
