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
#import "FirebaseExtension.h"
#import "KLBPlaygroundExtension.h"
#import <FirebaseCore/FirebaseCore.h>
#import <FirebaseAnalytics/FirebaseAnalytics.h>
#import <FirebaseMessaging/FirebaseMessaging.h>
#import <GoogleMobileAds/GoogleMobileAds.h>
#include "CPFInterface.h"
#include "CiOSPlatform.h"
#include "AdManager.h"
#include "KLBOpenSLNewEngine.h"

@interface FirebaseExtension () <FIRMessagingDelegate, GADFullScreenContentDelegate>
@end

@implementation FirebaseExtension

+ (id)sharedInstance
{
	static FirebaseExtension* sharedInstance = nil;
	static dispatch_once_t onceToken;
	dispatch_once(&onceToken, ^{
		sharedInstance = [[self alloc] init];
	});
	return sharedInstance;
}

- (id)init
{
	self = [super init];
	_status = 0;
	_rewardedAd = nil;
	_isEnable = NO;
	return self;
}

- (void)registerExtension
{
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"beforeDidFinishLaunchingWithOptions"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterInitialize"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"FirebaseOnExtensionEventRequest"];
}

- (void)beforeDidFinishLaunchingWithOptions:(UIApplication*)application launchOptions:(NSDictionary*)launchOptions
{
	[FIRApp configure];
	[FIRAnalytics setAnalyticsCollectionEnabled:NO];
	[[FIRMessaging messaging] setAutoInitEnabled:NO];
}

- (void)afterInitialize
{
	if(CPFInterface::getInstance().platform().getUserDefaults("FirebaseUserPermission")) {
		[FIRAnalytics setAnalyticsCollectionEnabled:YES];
		_isEnable = YES;
		[[FIRMessaging messaging] setDelegate:self];
		[[FIRMessaging messaging] setAutoInitEnabled:YES];
	}
}

- (void)messaging:(FIRMessaging*)messaging didReceiveRegistrationToken:(NSString*)fcmToken
{
	((CiOSPlatform&)CPFInterface::getInstance().platform()).setRemoteToken([fcmToken UTF8String]);
}

- (void)onExtensionEventRequest:(void*)data
{
	if(!_isEnable) {
		return;
	}
	std::list<const char*>* args = (std::list<const char*>*)data;
	klb_assertNull(args, "NO payload for the event !");

	const char* eventName = args->front();
	args->pop_front();

	if(args->size() % 2 == 0) {
		NSMutableDictionary* parameters = [[[NSMutableDictionary alloc] init] autorelease];
		std::list<const char*>::iterator it = args->begin();
		while(it != args->end()) {
			NSString* key = [NSString stringWithUTF8String:*it];
			++it;
			NSString* value = [NSString stringWithUTF8String:*it];
			++it;
			[parameters setObject:value forKey:key];
		}
		[FIRAnalytics logEventWithName:[NSString stringWithUTF8String:eventName] parameters:parameters];
	} else {
		[FIRAnalytics logEventWithName:[NSString stringWithUTF8String:eventName]
							parameters:@{[NSString stringWithUTF8String:"Error"]: [NSString stringWithUTF8String:"invalid KVP format"]}];
	}
}

- (void)PreloadRewardedAd:(BOOL)isNPA :(const char*)placement
{
	if(!_isEnable) {
		IAdManager::getInstance()->onAdResult(1, 0, "GDPR failed");
		return;
	}
	if(_status == 1) {
		return;
	}
	_status = 1;

	NSString* adUnitID = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"Ad_Unit_ID"];
	GADRequest* request = [GADRequest request];
	if(isNPA) {
		GADExtras* extras = [[GADExtras alloc] init];
		extras.additionalParameters = @{@"npa": @"1"};
		[request registerAdNetworkExtras:extras];
	}
	[GADRewardedAd loadWithAdUnitID:adUnitID request:request completionHandler:^(GADRewardedAd* ad, NSError* error) {
		if(error) {
			_rewardedAd = nil;
			IAdManager::getInstance()->onAdResult(1, 0, [[error description] UTF8String]);
			_status = 0;
		} else {
			self.rewardedAd = ad;
			_rewardedAd.fullScreenContentDelegate = self;
			IAdManager::getInstance()->onAdResult(0, 0, "didPreload");
			_status = 2;
		}
	}];
}

- (void)ShowRewardedAd
{
	if(_isEnable && _status == 2 && _rewardedAd) {
		UIViewController* viewController = [((CiOSPlatform&)CPFInterface::getInstance().platform()).getView() getViewController];
		_status = 3;
		[_rewardedAd presentFromRootViewController:viewController userDidEarnRewardHandler:^{
			IAdManager::getInstance()->onAdResult(0, 2, "rewardedAd:userDidEarnReward");
			_status = 4;
			_rewardedAd = nil;
			prepareOpenSLPlayback(true);
		}];
	}
}

- (void)adDidPresentFullScreenContent:(id<GADFullScreenPresentingAd>)ad
{
	IAdManager::getInstance()->onAdResult(0, 1, "rewardedAd:rewardedAdDidPresent");
}

- (void)ad:(id<GADFullScreenPresentingAd>)ad didFailToPresentFullScreenContentWithError:(NSError*)error
{
	_status = 0;
	IAdManager::getInstance()->onAdResult(1, 1, [[error description] UTF8String]);
}

- (void)adDidDismissFullScreenContent:(id<GADFullScreenPresentingAd>)ad
{
	int status = _status;
	_status = 0;
	if(status == 4) {
		IAdManager::getInstance()->onAdResult(0, 3, "did dismiss");
	} else {
		IAdManager::getInstance()->onAdResult(1, 2, "rewardedAdDidDismiss");
	}
	prepareOpenSLPlayback(true);
}

@end
