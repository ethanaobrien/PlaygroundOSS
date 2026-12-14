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
#ifndef SDKWrapper_h
#define SDKWrapper_h

#import <Foundation/Foundation.h>
#import <StoreKit/StoreKit.h>

@interface SKWPriceInfo : NSObject

@property (nonatomic, retain) NSDecimalNumber* price;
@property (nonatomic, retain) NSLocale* priceLocale;

@end

@interface SDKWrapper : NSObject

+ (NSMutableDictionary*)GetPriceDict;
+ (NSMutableDictionary*)GetPriceInfoDict;
+ (void)onLoad;
+ (void)onForeground;
+ (void)onBackground;
+ (void)onTerminate;
+ (void)onActive;
+ (void)onGetProducts:(SKProductsResponse*)response;
+ (void)onPayment:(SKPaymentTransaction*)transaction;

@end

#endif // SDKWrapper_h
