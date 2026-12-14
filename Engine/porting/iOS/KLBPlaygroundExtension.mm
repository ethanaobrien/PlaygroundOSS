//
//  KLBPlaygroundExtension.mm
//  GameEngine
//
//

#import "KLBPlaygroundExtension.h"
#import "FirebaseExtension.h"
#import "AppsFlyerExtension.h"
#import "BacktraceExtension.h"

@implementation KLBPlaygroundExtension

+ (id)sharedInstance
{
    static KLBPlaygroundExtension * sharedInstance = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        sharedInstance = [[self alloc] init];
    });
    return sharedInstance;
}

- (id)init
{
    self = [super init];
    if (self) {
        extensionMapping = [[NSMutableDictionary alloc] init];
    }
    return self;
}

- (void)dealloc
{
    [extensionMapping dealloc];
    [super dealloc];
}

- (void)registerExtensionForAction:(id)extension onEvent:(NSString *)action
{
    NSMutableArray * extensions = [extensionMapping objectForKey:action];
    if (!extensions) {
        extensions = [[NSMutableArray alloc] init];
        [extensionMapping setObject:extensions forKey:action];
    }
    [extensions addObject:extension];
}

- (void)registerExtensions
{
    [[FirebaseExtension sharedInstance] registerExtension];
    [[AppsFlyerExtension sharedInstance] registerExtension];
    [[BacktraceExtension sharedInstance] registerExtension];
}

- (void)onExtensionEventRequest:(NSString *)action data:(void *)data
{
    NSArray * extensions = [extensionMapping objectForKey:action];
    for (id extension in extensions) {
        [extension onExtensionEventRequest:data];
    }
}

- (void)afterInitialize
{
    [self performEventsOnExtensions:@"afterInitialize" handler:^(id extension) {
        [extension afterInitialize];
    }];
}

- (void)performEventsOnExtensions:(NSString *)action handler:(void (^)(id extension))handler
{
    NSArray * extensions = [extensionMapping objectForKey:action];
    for (id extension in extensions) {
        handler(extension);
    }
}

- (void)beforeDidFinishLaunchingWithOptions:(UIApplication *)application launchOptions:(NSDictionary *)launchOptions
{
    [self performEventsOnExtensions:@"beforeDidFinishLaunchingWithOptions" handler:^(id extension) {
        [extension beforeDidFinishLaunchingWithOptions:application launchOptions:launchOptions];
    }];
}

- (void)afterDidFinishLaunchingWithOptions:(UIApplication *)application launchOptions:(NSDictionary *)launchOptions
{
    [self performEventsOnExtensions:@"afterDidFinishLaunchingWithOptions" handler:^(id extension) {
        [extension afterDidFinishLaunchingWithOptions:application launchOptions:launchOptions];
    }];
}

- (void)afterApplication:(UIApplication *)application openURL:(NSURL *)url sourceApplication:(NSString *)sourceApplication annotation:(id)annotation
{
    [self performEventsOnExtensions:@"afterApplication" handler:^(id extension) {
        [extension afterApplication:application openURL:url sourceApplication:sourceApplication annotation:annotation];
    }];
}

- (void)afterOpenURL:(UIApplication *)application openURL:(NSURL *)url options:(NSDictionary *)options
{
    [self performEventsOnExtensions:@"afterOpenURL" handler:^(id extension) {
        [extension afterOpenURL:application openURL:url options:options];
    }];
}

- (void)beforeApplicationWillResignActive:(UIApplication *)application
{
    [self performEventsOnExtensions:@"beforeApplicationWillResignActive" handler:^(id extension) {
        [extension beforeApplicationWillResignActive:application];
    }];
}

- (void)afterApplicationWillResignActive:(UIApplication *)application
{
    [self performEventsOnExtensions:@"afterApplicationWillResignActive" handler:^(id extension) {
        [extension afterApplicationWillResignActive:application];
    }];
}

- (void)beforeApplicationDidEnterBackground:(UIApplication *)application
{
    [self performEventsOnExtensions:@"beforeApplicationDidEnterBackground" handler:^(id extension) {
        [extension beforeApplicationDidEnterBackground:application];
    }];
}

- (void)afterApplicationDidEnterBackground:(UIApplication *)application
{
    [self performEventsOnExtensions:@"afterApplicationDidEnterBackground" handler:^(id extension) {
        [extension afterApplicationDidEnterBackground:application];
    }];
}

- (void)beforeApplicationWillEnterForeground:(UIApplication *)application
{
    [self performEventsOnExtensions:@"beforeApplicationWillEnterForeground" handler:^(id extension) {
        [extension beforeApplicationWillEnterForeground:application];
    }];
}

- (void)afterApplicationWillEnterForeground:(UIApplication *)application
{
    [self performEventsOnExtensions:@"afterApplicationWillEnterForeground" handler:^(id extension) {
        [extension afterApplicationWillEnterForeground:application];
    }];
}

- (void)beforeApplicationDidBecomeActive:(UIApplication *)application
{
    [self performEventsOnExtensions:@"beforeApplicationDidBecomeActive" handler:^(id extension) {
        [extension beforeApplicationDidBecomeActive:application];
    }];
}

- (void)afterApplicationDidBecomeActive:(UIApplication *)application
{
    [self performEventsOnExtensions:@"afterApplicationDidBecomeActive" handler:^(id extension) {
        [extension afterApplicationDidBecomeActive:application];
    }];
}

- (void)beforeApplicationWillTerminate:(UIApplication *)application
{
    [self performEventsOnExtensions:@"beforeApplicationWillTerminate" handler:^(id extension) {
        [extension beforeApplicationWillTerminate:application];
    }];
}

- (void)afterApplicationWillTerminate:(UIApplication *)application
{
    [self performEventsOnExtensions:@"afterApplicationWillTerminate" handler:^(id extension) {
        [extension afterApplicationWillTerminate:application];
    }];
}

- (void)onContinueUserActivity:(NSUserActivity *)userActivity restorationHandler:(void (^)(NSArray *))restorationHandler
{
    [self performEventsOnExtensions:@"onContinueUserActivity" handler:^(id extension) {
        [extension onContinueUserActivity:userActivity restorationHandler:restorationHandler];
    }];
}

- (void)beforeAssertFunction:(char *)message
{
    [self performEventsOnExtensions:@"beforeAssertFunction" handler:^(id extension) {
        [extension beforeAssertFunction:message];
    }];
}

- (void)afterAssertFunction:(char *)message
{
    [self performEventsOnExtensions:@"afterAssertFunction" handler:^(id extension) {
        [extension afterAssertFunction:message];
    }];
}

- (void)beforeAssertLogFunction:(char *)message
{
    [self performEventsOnExtensions:@"beforeAssertLogFunction" handler:^(id extension) {
        [extension beforeAssertLogFunction:message];
    }];
}

- (void)afterAssertLogFunction:(char *)message
{
    [self performEventsOnExtensions:@"afterAssertLogFunction" handler:^(id extension) {
        [extension afterAssertLogFunction:message];
    }];
}

- (void)afterCrashButtonClick
{
    [self performEventsOnExtensions:@"afterCrashButtonClick" handler:^(id extension) {
        [extension afterCrashButtonClick];
    }];
}

- (void)afterDidRegisterForRemoteNotificationsWithDeviceToken:(UIApplication *)application devToken:(NSData *)devToken
{
    [self performEventsOnExtensions:@"afterDidRegisterForRemoteNotificationsWithDeviceToken" handler:^(id extension) {
        [extension afterDidRegisterForRemoteNotificationsWithDeviceToken:application devToken:devToken];
    }];
}

- (void)finishStoreTransaction:(SKPaymentTransaction *)transaction
{
    [self performEventsOnExtensions:@"finishStoreTransaction" handler:^(id extension) {
        [extension finishStoreTransaction:transaction];
    }];
}

- (void)onInGameEvent:(NSString *)event
{
    [self performEventsOnExtensions:@"onInGameEvent" handler:^(id extension) {
        [extension onInGameEvent:event];
    }];
}

@end
