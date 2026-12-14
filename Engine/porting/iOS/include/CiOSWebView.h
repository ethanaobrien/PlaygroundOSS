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
//  CiOSWebView.h
//  GameEngine
//
//

#ifndef CiOSWebView_h
#define CiOSWebView_h

#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>

@protocol WebViewProtocol <NSObject>
- (void)scalesPageToFit:(BOOL)scalesPageToFit;
- (void)evaluateJavaScript:(NSString *)script;
- (void)onDealloc;
@end

@interface WKWebView (WebViewProtocolCategory) <WebViewProtocol>
@end

@interface CiOSWebView : UIView <WKUIDelegate, WKNavigationDelegate> {

@private
    NSString * m_token;
    NSString * m_region;
    NSString * m_bundleVersion;
    NSString * m_clientVersion;
    NSString * m_cKey;
    NSString * m_appID;
    NSString * m_userID;
    NSString * m_lang;
    
    NSString * m_os;
    NSString * m_version;
    NSString * m_timezone;

    id m_webView;
    NSMutableArray * m_whiteList;
}

- (id)init;
- (BOOL)isInWhiteList:(NSString *)url;
- (void)setWhiteList:(NSString *)url;
- (BOOL)isWebViewEqual:(id)webView;
- (void)setBgColor:(UIColor *)color;
- (void)setVisible:(BOOL)visible;
- (void)setFrame:(float)x :(float)y :(float)width :(float)height;
- (void)setCustomHeaders:(const char *)token :(const char *)region :(const char *)bundleVersion :(const char *)clientVersion :(const char *)consumerKey :(const char *)applicationId :(const char *)userId :(const char *)lang :(const char *)env;
- (BOOL)hasCustomHeaders:(NSURLRequest *)request;
- (void)loadRequest:(NSURLRequest *)request;
- (void)setScalesPageToFit:(BOOL)scalesPageToFit;
- (void)evaluateJavaScript:(NSString *)script;

@end

#endif
