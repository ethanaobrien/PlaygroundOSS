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
#ifndef BacktraceExtension_h
#define BacktraceExtension_h

#import <Foundation/Foundation.h>

// Backtrace crash reporting, with the engine's assert messages, Lua stack
// dumps and additional information attached to every report.
@interface BacktraceExtension : NSObject

@property (nonatomic, retain) NSString* backtraceURL;
@property (nonatomic, retain) NSString* backtraceToken;
@property (nonatomic, retain) NSMutableDictionary* extraData;
@property BOOL isEnable;

+ (id)sharedInstance;
- (void)registerExtension;
- (void)initBacktrace;
- (void)afterInitialize;
- (void)beforeAssertFunction:(char*)message;
- (void)beforeAssertLogFunction:(char*)message;
- (void)stockAdditionalInfo:(const char*)key value:(const char*)value isWithEncryption:(BOOL)isWithEncryption;
- (void)sendException:(const char*)message;
- (void)leaveBreadcrumb:(const char*)message;
- (void)afterCrashButtonClick;

@end

#endif // BacktraceExtension_h
