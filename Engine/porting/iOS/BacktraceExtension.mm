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
#import <CoreData/CoreData.h>
#import "BacktraceExtension.h"
#import "KLBPlaygroundExtension.h"
#import <Backtrace/Backtrace-Swift.h>
#import <Backtrace_PLCrashReporter/CrashReporter.h>
#include "CPFInterface.h"
#include "CKLBLuaEnv.h"
#include "KLBBase64.h"

@interface BacktraceExtension () <BacktraceClientDelegate>
@end

@implementation BacktraceExtension

+ (id)sharedInstance
{
	static BacktraceExtension* sharedInstance = nil;
	static dispatch_once_t onceToken;
	dispatch_once(&onceToken, ^{
		sharedInstance = [[self alloc] init];
	});
	return sharedInstance;
}

- (id)init
{
	self = [super init];
	_backtraceURL = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"backtrace_url"];
	_backtraceToken = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"backtrace_token"];
	_extraData = [[NSMutableDictionary alloc] init];
	_isEnable = NO;
	return self;
}

- (void)registerExtension
{
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterInitialize"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"beforeAssertFunction"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"beforeAssertLogFunction"];
	[[KLBPlaygroundExtension sharedInstance] registerExtensionForAction:self onEvent:@"afterCrashButtonClick"];
}

- (void)initBacktrace
{
	BacktraceCredentials* credentials = [[BacktraceCredentials alloc] initWithEndpoint:[NSURL URLWithString:_backtraceURL]
																				 token:_backtraceToken];
	BacktraceDatabaseSettings* dbSettings = [[BacktraceDatabaseSettings alloc] init];
	dbSettings.maxRecordCount = 1000;
	dbSettings.maxDatabaseSize = 10;
	dbSettings.retryInterval = 5;
	dbSettings.retryLimit = 3;
	dbSettings.retryBehaviour = RetryBehaviourInterval;
	dbSettings.retryOrder = RetryOrderStack;
	BacktraceClientConfiguration* configuration = [[BacktraceClientConfiguration alloc] initWithCredentials:credentials
																								 dbSettings:dbSettings
																							  reportsPerMin:3
																					allowsAttachingDebugger:YES
																								  detectOOM:NO];
	BacktraceClient.shared = [[BacktraceClient alloc] initWithConfiguration:configuration
															  crashReporter:[[BacktraceCrashReporter alloc] initWithConfig:PLCrashReporterConfig.defaultConfiguration]
																	  error:nil];
	BacktraceClient.shared.delegate = self;
	_isEnable = YES;
}

- (void)afterInitialize
{
	if(CPFInterface::getInstance().platform().getUserDefaults("BacktraceUserPermission")) {
		[self initBacktrace];
	}
}

- (void)beforeAssertFunction:(char*)message
{
}

- (void)beforeAssertLogFunction:(char*)message
{
	if(!_isEnable) {
		return;
	}
	[self stockAdditionalInfo:"ErrMsg" value:message isWithEncryption:NO];

	NSTimeZone* timeZone = [NSTimeZone timeZoneWithAbbreviation:@"UTC"];
	NSDate* now = [[[NSDate alloc] init] autorelease];
	NSCalendar* calendar = [NSCalendar currentCalendar];
	[calendar setTimeZone:timeZone];
	NSDateComponents* components = [calendar components:(NSCalendarUnitYear | NSCalendarUnitMonth | NSCalendarUnitDay | NSCalendarUnitHour)
											   fromDate:now];
	NSString* tombStone = [NSString stringWithFormat:@"%ld-%ld-%ld-%ld-%ld",
						   [components year], [components month], [components day], [components hour], [components minute]];
	[self stockAdditionalInfo:"tomb_stone" value:[tombStone UTF8String] isWithEncryption:NO];

	char luaDump[1024] = {0};
	CKLBLuaEnv::getInstance().dumpLuaStack(luaDump, sizeof(luaDump), true);
	[self stockAdditionalInfo:"luaDump" value:luaDump isWithEncryption:NO];
}

- (void)stockAdditionalInfo:(const char*)key value:(const char*)value isWithEncryption:(BOOL)isWithEncryption
{
	if(!_isEnable) {
		return;
	}
	if(!isWithEncryption) {
		NSString* keyString = [NSString stringWithUTF8String:key];
		NSString* valueString = [NSString stringWithUTF8String:value];
		[_extraData setObject:valueString forKey:keyString];
		BacktraceClient.shared.attributes = _extraData;
	} else {
		size_t keyLength = strlen(key);
		u32 encodedKeyLength = keyLength * 2;
		char* encodedKey = KLBNEWA(char, encodedKeyLength);
		KLBNetAPI_encodeBase64(key, keyLength, encodedKey, &encodedKeyLength);

		size_t valueLength = strlen(value);
		u32 encodedValueLength = valueLength * 2;
		char* encodedValue = KLBNEWA(char, encodedValueLength);
		KLBNetAPI_encodeBase64(value, valueLength, encodedValue, &encodedValueLength);

		NSString* keyString = [NSString stringWithUTF8String:encodedKey];
		NSString* valueString = [NSString stringWithUTF8String:encodedValue];
		[_extraData setObject:valueString forKey:keyString];
		BacktraceClient.shared.attributes = _extraData;

		KLBDELETEA(encodedKey);
		KLBDELETEA(encodedValue);
	}
}

- (void)sendException:(const char*)message
{
	if(!_isEnable) {
		return;
	}
	NSArray* attachmentPaths = @[];
	NSException* exception = [NSException exceptionWithName:[NSString stringWithUTF8String:message] reason:nil userInfo:nil];
	[[BacktraceClient shared] sendWithException:exception attachmentPaths:attachmentPaths completion:^(BacktraceResult* result) {
	}];
}

- (void)leaveBreadcrumb:(const char*)message
{
}

- (void)afterCrashButtonClick
{
}

- (BacktraceReport*)willSend:(BacktraceReport*)report
{
	NSMutableDictionary* attributes = [[report attributes] mutableCopy];
	[attributes addEntriesFromDictionary:_extraData];
	report.attributes = attributes;
	return report;
}

- (void)serverDidFail:(NSError*)error
{
}

- (void)serverDidRespond:(BacktraceResult*)result
{
}

- (NSURLRequest*)willSendRequest:(NSURLRequest*)request
{
	return request;
}

- (void)didReachLimit:(BacktraceResult*)result
{
}

@end
