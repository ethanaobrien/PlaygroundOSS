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

#import "SDKWrapper.h"

static NSMutableDictionary* s_priceDict		= [NSMutableDictionary dictionary];
static NSMutableDictionary* s_priceInfoDict	= [NSMutableDictionary dictionary];

@implementation SDKWrapper

+ (NSMutableDictionary*)GetPriceDict
{
	return s_priceDict;
}

+ (NSMutableDictionary*)GetPriceInfoDict
{
	return s_priceInfoDict;
}

+ (void)onLoad
{
	[[NSUserDefaults standardUserDefaults] setBool:NO forKey:@"isDisableGameCenter"];
	[[NSUserDefaults standardUserDefaults] synchronize];
}

+ (void)onForeground
{
	[[NSUserDefaults standardUserDefaults] setBool:NO forKey:@"isDisableGameCenter"];
	[[NSUserDefaults standardUserDefaults] synchronize];
}

+ (void)onBackground
{
}

+ (void)onTerminate
{
}

+ (void)onActive
{
}

+ (void)onGetProducts:(SKProductsResponse*)response
{
	[s_priceDict removeAllObjects];
	[s_priceInfoDict removeAllObjects];
	for(SKProduct* product in response.products) {
		[s_priceDict setObject:[NSString stringWithFormat:@"%@", product.price] forKey:product.productIdentifier];

		SKWPriceInfo* info = [[SKWPriceInfo alloc] init];
		info.price = [[NSDecimalNumber alloc] initWithDecimal:[product.price decimalValue]];
		info.priceLocale = [[NSLocale alloc] initWithLocaleIdentifier:[product.priceLocale localeIdentifier]];
		[s_priceInfoDict setObject:info forKey:product.productIdentifier];
	}
}

+ (void)onPayment:(SKPaymentTransaction*)transaction
{
	NSString* productIdentifier = transaction.payment.productIdentifier;
	[s_priceDict objectForKey:productIdentifier];
}

@end

@implementation SKWPriceInfo

@synthesize price = _price;
@synthesize priceLocale = _priceLocale;

@end
