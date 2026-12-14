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
#import "AppsFlyerExtension.h"
#import "KLBPlaygroundExtension.h"
#import "SDKWrapper.h"
#import <AppsFlyerLib/AppsFlyerLib.h>
#include "CPFInterface.h"
#include <list>
@interface AppsFlyerExtension () <AppsFlyerLibDelegate>
@end

@implementation AppsFlyerExtension

+ (id)sharedInstance
{
	static AppsFlyerExtension* sharedInstance = nil;
	static dispatch_once_t onceToken;
	dispatch_once(&onceToken, ^{
		sharedInstance = [[self alloc] init];
	});
	return sharedInstance;
}

- (void)registerExtension
{
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterDidFinishLaunchingWithOptions"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterApplicationDidBecomeActive"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"finishStoreTransaction"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"appsFlyerOnExtensionEventRequest"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"onContinueUserActivity"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterApplication"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterOpenURL"];
}

- (id)init
{
	self = [super init];
	_appsFlyerDevKey = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"appsFlyer_dev_key"];
	_appsFlyerAppId = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"appsFlyer_app_id"];
	_isEnable = NO;
	return self;
}

- (void)onContinueUserActivity:(NSUserActivity*)userActivity restorationHandler:(void (^)(NSArray*))restorationHandler
{
	if(_isEnable) {
		[[AppsFlyerLib shared] continueUserActivity:userActivity restorationHandler:restorationHandler];
	}
}

- (void)afterDidFinishLaunchingWithOptions:(UIApplication*)application launchOptions:(NSDictionary*)launchOptions
{
	[AppsFlyerLib shared].disableCollectASA = YES;
	[AppsFlyerLib shared].appsFlyerDevKey = _appsFlyerDevKey;
	[AppsFlyerLib shared].appleAppID = _appsFlyerAppId;
}

- (void)afterApplicationDidBecomeActive:(UIApplication*)application
{
	[AppsFlyerLib shared].delegate = self;
}

- (void)finishStoreTransaction:(SKPaymentTransaction*)transaction
{
	if(!_isEnable) {
		return;
	}
	NSString* productIdentifier = transaction.payment.productIdentifier;
	if(!productIdentifier) {
		return;
	}
	NSString* price = [[SDKWrapper GetPriceDict] objectForKey:productIdentifier];
	if(!price) {
		return;
	}
	NSString* currency = [[[[SDKWrapper GetPriceInfoDict] objectForKey:productIdentifier] priceLocale] objectForKey:NSLocaleCurrencyCode];
	[[AppsFlyerLib shared] logEvent:@"af_purchase" withValues:@{
		@"af_content_id": productIdentifier,
		@"af_content_type": @"NORMAL",
		@"af_revenue": price,
		@"af_currency": currency
	}];
}

- (void)onExtensionEventRequest:(void*)data
{
	std::list<const char*>* args = (std::list<const char*>*)data;
	klb_assertNull(args, "At least need a event name !");

	const char* eventName = args->front();
	args->pop_front();

	if(strcmp(eventName, "eng_start_appsFlyer") == 0) {
		if(CPFInterface::getInstance().platform().getUserDefaults("AppsflyerUserPermission")) {
			[AppsFlyerLib shared].disableCollectASA = NO;
			_isEnable = YES;
			[[AppsFlyerLib shared] start];
		}
		return;
	}
	if(!_isEnable) {
		return;
	}

	if(strcmp(eventName, "set_customer_user_id") == 0) {
		const char* customerUserID = args->front();
		[[AppsFlyerLib shared] setCustomerUserID:[NSString stringWithUTF8String:customerUserID]];
	} else if(strcmp(eventName, "track_kpi_install") == 0) {
		NSDictionary* values = @{@"af_param_1": @"kpi_install"};
		[[AppsFlyerLib shared] logEvent:@"af_complete_registration" withValues:values];
	} else {
		klb_assertNull(args->size() <= 2, "Too many arguments !");
		NSMutableDictionary* values = nil;
		if(!args->empty()) {
			NSString* keys[] = {@"af_content_id", @"af_param_1"};
			values = [[[NSMutableDictionary alloc] init] autorelease];
			int i = 0;
			for(std::list<const char*>::iterator it = args->begin(); it != args->end(); ++it) {
				[values setObject:[NSString stringWithUTF8String:*it] forKey:keys[i++]];
			}
		}
		[[AppsFlyerLib shared] logEvent:[NSString stringWithUTF8String:eventName] withValues:values];
	}
}

- (void)onConversionDataReceived:(NSDictionary*)installData
{
	if(!_isEnable) {
		return;
	}
	id status = [installData objectForKey:@"af_status"];
	if([status isEqualToString:@"Non-organic"]) {
		id sourceID = [installData objectForKey:@"media_source"];
		id campaign = [installData objectForKey:@"campaign"];
	} else if([status isEqualToString:@"Organic"]) {
	}
}

- (void)onConversionDataRequestFailure:(NSError*)error
{
}

- (void)afterApplication:(UIApplication*)application openURL:(NSURL*)url sourceApplication:(NSString*)sourceApplication annotation:(id)annotation
{
	if([[url scheme] isEqualToString:@"lovelive-jp-klab"] && [[url host] isEqualToString:@"link"]) {
		[[AppsFlyerLib shared] handleOpenURL:url sourceApplication:sourceApplication withAnnotation:annotation];
	}
}

- (void)afterOpenURL:(UIApplication*)application openURL:(NSURL*)url options:(NSDictionary*)options
{
	if([[url scheme] isEqualToString:@"lovelive-jp-klab"] && [[url host] isEqualToString:@"link"]) {
		[[AppsFlyerLib shared] handleOpenUrl:url options:options];
	}
}

- (void)onConversionDataFail:(NSError*)error
{
}

- (void)onConversionDataSuccess:(NSDictionary*)conversionInfo
{
}

@end
