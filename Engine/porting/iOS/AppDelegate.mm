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
//
//  AppDelegate.m
//  GameEngine
//
//
#import <UIKit/UIApplication.h>
#import "AppDelegate.h"

#import "ViewController.h"
#import "KLBPlaygroundExtension.h"
#import "SDKWrapper.h"
#include "CPFInterface.h"
#include "CiOSPlatform.h"
#include "KLBOpenSLNewEngine.h"
#include "NotificationManager.h"
#include "exception_handler.h"

void sendScreenTrackingData();
void retryPushNotification(UNNotificationContent * content);

@implementation AppDelegate

@synthesize window = _window;
@synthesize viewController = _viewController;
@synthesize osVer = _osVer;

- (void)dealloc
{
    [_window release];
    [_viewController release];
    [super dealloc];
}

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions
{
    [[KLBPlaygroundExtension sharedInstance] registerExtensions];
    [[KLBPlaygroundExtension sharedInstance] beforeDidFinishLaunchingWithOptions:application launchOptions:launchOptions];

    new google_breakpad::ExceptionHandler(NULL, NULL, NULL, true, "");

    self.window = [[[UIWindow alloc] initWithFrame:[[UIScreen mainScreen] bounds]] autorelease];
    // Override point for customization after application launch.
    _osVer = [[[UIDevice currentDevice] systemVersion] floatValue];
    if (_osVer > 11.0f) {
        self.viewController = [[[ViewController alloc] initWithNibName:@"ViewController_autoLayout" bundle:nil] autorelease];
    } else {
        self.viewController = [[[ViewController alloc] initWithNibName:@"ViewController_autoLayout_without_SafeareaGuide" bundle:nil] autorelease];
    }
    self.window.rootViewController = self.viewController;
    [self.window makeKeyAndVisible];

    [[UIApplication sharedApplication] registerForRemoteNotifications];
    if (_osVer >= 10.0f) {
        [UNUserNotificationCenter currentNotificationCenter].delegate = self;
    }

    [[KLBPlaygroundExtension sharedInstance] afterDidFinishLaunchingWithOptions:application launchOptions:launchOptions];
    return YES;
}

- (void)applicationWillResignActive:(UIApplication *)application
{
    [[KLBPlaygroundExtension sharedInstance] beforeApplicationWillResignActive:application];
    [_viewController clearUITouches];
    [_viewController stopAnimation];
    [_viewController viewRecovery];
    if(CPFInterface::getInstance().isClient()) {
        IClientRequest& client = CPFInterface::getInstance().client();
        client.pauseGame(true);
        client.frameFlip(1);    // 1フレーム分まわす。経過時間は 1[ms] という扱い。
        KLBOpenSLNewEngine::getInstance()->onActivityPause();
    }
    sendScreenTrackingData();
    [[KLBPlaygroundExtension sharedInstance] afterApplicationWillResignActive:application];
}

- (void)applicationDidEnterBackground:(UIApplication *)application
{
    [[KLBPlaygroundExtension sharedInstance] beforeApplicationDidEnterBackground:application];
    /* バックグラウンドにいく */
    [_viewController clearUITouches];
    [_viewController stopAnimation];
    [_viewController viewRecovery]; // 
    [SDKWrapper onBackground];
    [self.window endEditing:YES];
    [[KLBPlaygroundExtension sharedInstance] afterApplicationDidEnterBackground:application];
}

- (void)applicationWillEnterForeground:(UIApplication *)application
{
    [[KLBPlaygroundExtension sharedInstance] beforeApplicationWillEnterForeground:application];
    /* フォアグラウンドに戻ってくる */
    [_viewController startAnimation];
    [_viewController viewRecovery];
    [SDKWrapper onForeground];
    [[KLBPlaygroundExtension sharedInstance] afterApplicationWillEnterForeground:application];
}

- (void)applicationDidBecomeActive:(UIApplication *)application
{
    [[KLBPlaygroundExtension sharedInstance] beforeApplicationDidBecomeActive:application];
    [SDKWrapper onActive];
    [_viewController startAnimation];
    [_viewController viewRecovery];
    if(CPFInterface::getInstance().isClient()) {
        CPFInterface::getInstance().client().pauseGame(false);
        KLBOpenSLNewEngine::getInstance()->onActivityResume();
        INotificationManager* notification = INotificationManager::getInstance();
        if(notification) notification->onActivityResume();
    }
    [self cancelFiredNotifications];
    [[KLBPlaygroundExtension sharedInstance] afterApplicationDidBecomeActive:application];
}

- (void)applicationWillTerminate:(UIApplication *)application
{
    [[KLBPlaygroundExtension sharedInstance] beforeApplicationWillTerminate:application];
    [SDKWrapper onTerminate];
    // make sure idleTimerDisabled is resetted
    [UIApplication sharedApplication].idleTimerDisabled = NO;
    [[KLBPlaygroundExtension sharedInstance] afterApplicationWillTerminate:application];
}

- (BOOL)application:(UIApplication *)application openURL:(NSURL *)url sourceApplication:(NSString *)sourceApplication annotation:(id)annotation
{
    [[KLBPlaygroundExtension sharedInstance] afterApplication:application openURL:url sourceApplication:sourceApplication annotation:annotation];
    [self handleOpenURL:url];
    return YES;
}

- (void)cancelFiredNotifications
{
    if (_osVer < 10.0f) {
        UIApplication * app = [UIApplication sharedApplication];
        NSArray * notifications = [[NSArray alloc] initWithArray:[app scheduledLocalNotifications] copyItems:YES];
        [UIApplication sharedApplication].applicationIconBadgeNumber = 0;
        [[UIApplication sharedApplication] cancelAllLocalNotifications];
        for (UILocalNotification * notification in notifications) {
            [app scheduleLocalNotification:notification];
        }
    } else {
        [[UNUserNotificationCenter currentNotificationCenter] removeAllDeliveredNotifications];
    }
}

- (BOOL)application:(UIApplication *)application openURL:(NSURL *)url options:(NSDictionary *)options
{
    [[KLBPlaygroundExtension sharedInstance] afterOpenURL:application openURL:url options:options];
    [self handleOpenURL:url];
    return YES;
}

- (void)handleOpenURL:(NSURL *)url
{
    if(CPFInterface::getInstance().isPlatform()) {
        if (_osVer >= 9.0f) {
            ((CiOSPlatform&)CPFInterface::getInstance().platform()).dismissSafariViewController();
        }
        if ([[url host] isEqualToString:@"auth"]) {
            NSString * query = [url query];
            bool error = [query rangeOfString:@"error="].location != NSNotFound
                      || [query rangeOfString:@"code="].location == NSNotFound;
            ((CiOSPlatform&)CPFInterface::getInstance().platform()).onKLabIdResult(error, [query UTF8String]);
        }
    }
}

- (NSUInteger)application:(UIApplication *)application supportedInterfaceOrientationsForWindow:(UIWindow *)window
{
    return UIInterfaceOrientationMaskLandscape;
}

- (BOOL)application:(UIApplication *)application continueUserActivity:(NSUserActivity *)userActivity restorationHandler:(void (^)(NSArray *))restorationHandler
{
    [[KLBPlaygroundExtension sharedInstance] onContinueUserActivity:userActivity restorationHandler:restorationHandler];
    return YES;
}

- (void)application:(UIApplication *)application didRegisterUserNotificationSettings:(UIUserNotificationSettings *)notificationSettings
{
    INotificationManager* notification = INotificationManager::getInstance();
    klb_assertNull(notification, "Failed to get notification manager");
    if([notificationSettings types]) {
        notification->notify(0, 0, "Permission granted");
    } else {
        notification->notify(1, 1, "Failed to get permission");
    }
}

- (void)application:(UIApplication *)app didRegisterForRemoteNotificationsWithDeviceToken:(NSData *)devToken
{
}

- (void)application:(UIApplication *)app didFailToRegisterForRemoteNotificationsWithError:(NSError *)error
{
    INotificationManager* notification = INotificationManager::getInstance();
    if(notification) {
        notification->notify(1, 1, [[error description] UTF8String]);
    }
}

- (void)application:(UIApplication *)application didReceiveRemoteNotification:(NSDictionary *)userInfo fetchCompletionHandler:(void (^)(UIBackgroundFetchResult))completionHandler
{
    UIApplicationState state = [application applicationState];
    NSString * nid = [userInfo objectForKey:@"nid"];
    if (nid) {
        std::list<const char*> args;
        if (state == UIApplicationStateInactive || state == UIApplicationStateBackground) {
            args.push_back("NotificationOpened");
        } else {
            args.push_back("NotificationIgnored");
        }
        args.push_back("nid");
        args.push_back([nid UTF8String]);
        [[KLBPlaygroundExtension sharedInstance] onExtensionEventRequest:@"FirebaseOnExtensionEventRequest" data:&args];
        completionHandler(UIBackgroundFetchResultNewData);
    }
}

- (void)userNotificationCenter:(UNUserNotificationCenter *)center willPresentNotification:(UNNotification *)notification withCompletionHandler:(void (^)(UNNotificationPresentationOptions))completionHandler
{
    UNNotificationContent * content = notification.request.content;
    if ([notification.request.trigger isMemberOfClass:[UNPushNotificationTrigger class]]) {
        NSString * nid = [content.userInfo objectForKey:@"nid"];
        if (nid) {
            std::list<const char*> args;
            args.push_back("NotificationIgnored");
            args.push_back("nid");
            args.push_back([nid UTF8String]);
            [[KLBPlaygroundExtension sharedInstance] onExtensionEventRequest:@"FirebaseOnExtensionEventRequest" data:&args];
        }
    }
    retryPushNotification(content);
    completionHandler(UNNotificationPresentationOptionNone);
}

@end
