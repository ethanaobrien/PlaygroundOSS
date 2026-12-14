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
//  CiOSWebView.cpp
//  GameEngine
//
//

#import "CiOSWebView.h"
#include "CPFInterface.h"
#include "CiOSWidget.h"

static int nonceSeed = 0;

@implementation WKWebView (WebViewProtocolCategory)

- (void)scalesPageToFit:(BOOL)scalesPageToFit
{
}

- (void)onDealloc
{
    [self stopLoading];
    self.UIDelegate = nil;
    self.navigationDelegate = nil;
}

- (void)evaluateJavaScript:(NSString *)script
{
    [self evaluateJavaScript:script completionHandler:nil];
}

@end

@implementation CiOSWebView

- (id)init
{
    self = [super init];

    WKWebView * webView = [[WKWebView alloc] init];
    webView.UIDelegate = self;
    webView.navigationDelegate = self;
    webView.autoresizingMask = UIViewAutoresizingFlexibleWidth;
    webView.opaque = NO;             // 不透明をNO状態にすることで透過が可能
    if ([[[UIDevice currentDevice] systemVersion] floatValue] >= 9.0f) {
        webView.allowsLinkPreview = NO;
    }
    ((UIScrollView *)[[webView subviews] objectAtIndex:0]).bounces = NO;
    m_webView = webView;

    m_whiteList = [NSMutableArray new];
    [self addSubview:m_webView];

    return self;
}

- (BOOL)isInWhiteList:(NSString *)url
{
    if ([m_whiteList count] == 0) {
        return YES;
    }

    for (NSString * prefix in m_whiteList) {
        if ([url rangeOfString:prefix].location != NSNotFound) {
            return YES;
        }
    }

    return NO;
}

- (void)setWhiteList:(NSString *)url
{
    [m_whiteList addObject:url];
}

- (BOOL)isWebViewEqual:(id)webView
{
    return m_webView == webView;
}

- (void)setBgColor:(UIColor *)color
{
    [m_webView setBackgroundColor:color];
}

- (void)setVisible:(BOOL)visible
{
    [self setHidden:!visible];
    [m_webView setHidden:!visible];
}

- (void)setFrame:(float)x :(float)y :(float)width :(float)height
{
    [self setFrame:CGRectMake(x, y, width, height)];
    [m_webView setFrame:CGRectMake(0, 0, width, height)];
}

- (void)setCustomHeaders:(const char *)token :(const char *)region :(const char *)bundleVersion :(const char *)clientVersion :(const char *)consumerKey :(const char *)applicationId :(const char *)userId :(const char *)lang :(const char *)env
{
    [m_token release];
    [m_region release];
    [m_bundleVersion release];
    [m_clientVersion release];
    [m_cKey release];
    [m_appID release];
    [m_userID release];
    [m_lang release];
    [m_os release];
    [m_version release];
    [m_timezone release];

    if(token) m_token = [[NSString stringWithUTF8String:token] retain];
    if(region) m_region = [[NSString stringWithUTF8String:region] retain];
    if(bundleVersion) m_bundleVersion = [[NSString stringWithUTF8String:bundleVersion] retain];
    if(clientVersion) m_clientVersion = [[NSString stringWithUTF8String:clientVersion] retain];
    if(consumerKey) m_cKey = [[NSString stringWithUTF8String:consumerKey] retain];
    if(applicationId) m_appID = [[NSString stringWithUTF8String:applicationId] retain];
    if(userId) m_userID = [[NSString stringWithUTF8String:userId] retain];
    if(lang) m_lang = [[NSString stringWithUTF8String:lang] retain];
    
    NSString * nsenv = [NSString stringWithUTF8String:env];
    NSArray * arr = [nsenv componentsSeparatedByString:@";"];
    m_os = [[arr objectAtIndex:0] retain];
    m_version = [[arr objectAtIndex:1] retain];
    m_timezone = [[arr objectAtIndex:2] retain];
}

- (BOOL)hasCustomHeaders:(NSURLRequest *)request
{
    NSDictionary *headers = [request allHTTPHeaderFields];

    for(NSString *key in [headers allKeys]) {
        if([[key lowercaseString] isEqualToString:@"os"]) {
            return YES;
        }
    }

    return NO;
}

- (void)loadRequest:(NSURLRequest *)request
{
    NSMutableURLRequest * mutableRequest = (NSMutableURLRequest *)[request mutableCopy];

    if(m_bundleVersion) [mutableRequest setValue:m_bundleVersion forHTTPHeaderField:@"Bundle-Version"];
    if(m_clientVersion) [mutableRequest setValue:m_clientVersion forHTTPHeaderField:@"Client-Version"];
    if(m_version) [mutableRequest setValue:m_version forHTTPHeaderField:@"OS-Version"];
    if(m_os) [mutableRequest setValue:m_os forHTTPHeaderField:@"OS"];
    if(m_timezone) [mutableRequest setValue:m_timezone forHTTPHeaderField:@"Time-Zone"];
    if(m_region) [mutableRequest setValue:m_region forHTTPHeaderField:@"Region"];
    [mutableRequest setValue:@"straightforward" forHTTPHeaderField:@"API-Model"];
    if(m_appID) [mutableRequest setValue:m_appID forHTTPHeaderField:@"Application-ID"];
    if(m_userID) [mutableRequest setValue:m_userID forHTTPHeaderField:@"User-ID"];
    if(m_lang) [mutableRequest setValue:m_lang forHTTPHeaderField:@"LANG"];
	time_t now;
	time(&now);

    NSString * auth = [NSString stringWithFormat:@"consumerKey=%@&token=%@&version=1.1&timeStamp=%ld&nonce=WV%d", m_cKey, m_token, now, nonceSeed];
    nonceSeed++;
    [mutableRequest setValue:auth forHTTPHeaderField:@"Authorize"];
    
    [m_webView loadRequest:mutableRequest];
}

- (void)dealloc
{
    [m_token release];
    [m_region release];
    [m_bundleVersion release];
    [m_clientVersion release];
    [m_cKey release];
    [m_appID release];
    [m_userID release];
    [m_lang release];
    [m_os release];
    [m_version release];
    [m_timezone release];

    [m_webView onDealloc];
    [m_webView release];
    [m_whiteList release];
    [self release];
    
    [super dealloc];
}

- (void)setScalesPageToFit:(BOOL)scalesPageToFit
{
    [m_webView scalesPageToFit:scalesPageToFit];
}

- (void)evaluateJavaScript:(NSString *)script
{
    [m_webView evaluateJavaScript:script];
}

- (void)webView:(WKWebView *)webView didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error
{
    CPFInterface::getInstance().platform().logging(">>>>>>>>> [web view] didFailLoadWithError %@", error);
    
    // URL更新がキャンセルされた際にもエラーとなる...なのでキャンセルはエラーとせずスルーするように変更 2013.3.8
    if( [error code] == NSURLErrorCancelled ) return;
    
    // 対象となるWidgetを検索する
    CiOSWebWidget * pWidget = CiOSWebWidget::searchWidget(webView);
    // native call の処理を記述。
    CPFInterface::getInstance().client().controlEvent(IClientRequest::E_FAILEDLOADWEB, pWidget, 0, 0, 0, 0);
}

// WebViewによるロードが開始された
- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation
{
    // 対象となるWidgetを検索する
    CiOSWebWidget * pWidget = CiOSWebWidget::searchWidget(webView);
    // native call の処理を記述。
    CPFInterface::getInstance().client().controlEvent(IClientRequest::E_DIDSTARTLOADWEB, pWidget, 0, 0, 0, 0);
    CPFInterface::getInstance().platform().logging(">>>>>>>>> [web view] webViewDidStartLoad");
}

// WebViewによるロードが終わった
- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation
{
    // 対象となるWidgetを検索する
    CiOSWebWidget * pWidget = CiOSWebWidget::searchWidget(webView);
    const char * url = [[[webView URL] absoluteString] UTF8String];
    int dataLength = 0;
    if(url) {
        dataLength = strlen(url);
        dataLength = dataLength ? dataLength + 1 : 0;
    }
    // native call の処理を記述。
    CPFInterface::getInstance().client().controlEvent(IClientRequest::E_DIDLOADENDWEB, pWidget, dataLength, dataLength ? (void *)url : NULL, 0, NULL);
    CPFInterface::getInstance().platform().logging(">>>>>>>>> [web view] webViewDidFinishLoad");
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)navigationAction decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler
{
    NSURLRequest * request = navigationAction.request;

    if (![self isInWhiteList:[[request URL] absoluteString]]) {
        decisionHandler(WKNavigationActionPolicyCancel);

        CiOSWebWidget * pWidget = CiOSWebWidget::searchWidget(webView);
        NSMutableString * message = [NSMutableString stringWithUTF8String:"InvalidUrl:"];
        [message appendString:[[request URL] absoluteString]];
        const char * str = [message UTF8String];
        CPFInterface::getInstance().client().controlEvent(IClientRequest::E_FAILEDLOADWEB, pWidget, strlen(str) + 1, (void *)str, 0, 0);
        return;
    }

    // ページ内遷移でカスタムヘッダが削られる事があるので、
    // 無い場合は付け足して投げ直す
    if ([[[request URL] host] rangeOfString:@"klabgames"].location != NSNotFound &&
        ![self hasCustomHeaders:request]) {
        
        [self loadRequest:request];
        decisionHandler(WKNavigationActionPolicyCancel);
        return;
    }

    // 対象となるWidgetを検索する
    CiOSWebWidget * pWidget = CiOSWebWidget::searchWidget(webView);
    NSString * requestString = [[request URL] absoluteString];

    if([requestString rangeOfString:@"native://"].location == NSNotFound) {
        // 通常の遷移の場合
        bool ret = pWidget->getJump();
        if( ret )
        {
            // linkへ飛ぶ時にloadRequestをしてやる必要がある
            if(navigationAction.navigationType == WKNavigationTypeLinkActivated)
            {
                [self loadRequest:request];
            }
        }
        decisionHandler(ret ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
        return;
    }

    // 要求された request String を、Widget の TmpString として記録する
    const char * keyString = [requestString UTF8String];
    pWidget->setTmpString(keyString + strlen("native://"));
    
    // native call の処理を記述。
    CPFInterface::getInstance().client().controlEvent(IClientRequest::E_URLJUMP, pWidget, 0, 0, 0, 0);

    // native call の時は遷移先が無いので NO を返す
    decisionHandler(WKNavigationActionPolicyCancel);
}

@end
