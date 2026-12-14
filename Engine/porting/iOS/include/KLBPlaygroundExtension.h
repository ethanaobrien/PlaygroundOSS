//
//  KLBPlaygroundExtension.h
//  GameEngine
//
//

#import <UIKit/UIKit.h>

@class SKPaymentTransaction;

// Dispatches application events to the registered SDK extensions.
@interface KLBPlaygroundExtension : NSObject
{
    NSMutableDictionary * extensionMapping;
}

+ (id)sharedInstance;

- (void)registerExtensionForAction:(id)extension onEvent:(NSString *)action;
- (void)registerExtensions;
- (void)onExtensionEventRequest:(NSString *)action data:(void *)data;
- (void)afterInitialize;
- (void)performEventsOnExtensions:(NSString *)action handler:(void (^)(id extension))handler;

- (void)beforeDidFinishLaunchingWithOptions:(UIApplication *)application launchOptions:(NSDictionary *)launchOptions;
- (void)afterDidFinishLaunchingWithOptions:(UIApplication *)application launchOptions:(NSDictionary *)launchOptions;
- (void)afterApplication:(UIApplication *)application openURL:(NSURL *)url sourceApplication:(NSString *)sourceApplication annotation:(id)annotation;
- (void)afterOpenURL:(UIApplication *)application openURL:(NSURL *)url options:(NSDictionary *)options;
- (void)beforeApplicationWillResignActive:(UIApplication *)application;
- (void)afterApplicationWillResignActive:(UIApplication *)application;
- (void)beforeApplicationDidEnterBackground:(UIApplication *)application;
- (void)afterApplicationDidEnterBackground:(UIApplication *)application;
- (void)beforeApplicationWillEnterForeground:(UIApplication *)application;
- (void)afterApplicationWillEnterForeground:(UIApplication *)application;
- (void)beforeApplicationDidBecomeActive:(UIApplication *)application;
- (void)afterApplicationDidBecomeActive:(UIApplication *)application;
- (void)beforeApplicationWillTerminate:(UIApplication *)application;
- (void)afterApplicationWillTerminate:(UIApplication *)application;
- (void)onContinueUserActivity:(NSUserActivity *)userActivity restorationHandler:(void (^)(NSArray *))restorationHandler;
- (void)beforeAssertFunction:(char *)message;
- (void)afterAssertFunction:(char *)message;
- (void)beforeAssertLogFunction:(char *)message;
- (void)afterAssertLogFunction:(char *)message;
- (void)afterCrashButtonClick;
- (void)afterDidRegisterForRemoteNotificationsWithDeviceToken:(UIApplication *)application devToken:(NSData *)devToken;
- (void)finishStoreTransaction:(SKPaymentTransaction *)transaction;
- (void)onInGameEvent:(NSString *)event;

@end
