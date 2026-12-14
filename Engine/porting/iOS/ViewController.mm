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
//  ViewController.m
//  GameEngine
//
//
;
#import "ViewController.h"
#import "NSData+Base64.h"
#include "CPFInterface.h"
#import "CiOSPlatform.h"
#import "EAGLView.h"
#import "SDKWrapper.h"
#import "KLBPlaygroundExtension.h"
#include "assert_klb.h"

@implementation ViewController

- (void)didReceiveMemoryWarning
{
    [super didReceiveMemoryWarning];
    // Release any cached data, images, etc that aren't in use.
}

NSMutableDictionary* transactionDict =[NSMutableDictionary dictionary];
#pragma mark - View lifecycle

- (void)viewDidLoad
{
    [super viewDidLoad];
    
    [UIApplication sharedApplication].statusBarHidden = YES;
    [self.view setFrame:[[UIScreen mainScreen] bounds]];
    self.view.contentScaleFactor = [EAGLView getScaleFactor];
    [viewGL startAnimation];
    [viewGL setViewController:self];

	// Do any additional setup after loading the view, typically from a nib.
    [SDKWrapper onLoad];
}
- (void)viewDidUnload
{
    [viewGL stopAnimation];
    [super viewDidUnload];
    // Release any retained subviews of the main view.
    // e.g. self.myOutlet = nil;
}

- (void)viewWillAppear:(BOOL)animated
{
    [super viewWillAppear:animated];
}

- (void)viewDidAppear:(BOOL)animated
{
    [super viewDidAppear:animated];
}

- (void)viewWillDisappear:(BOOL)animated
{
	[super viewWillDisappear:animated];
}

- (void)viewDidDisappear:(BOOL)animated
{
	[super viewDidDisappear:animated];
}

- (void)viewRecovery
{
    [viewGL setTimePrev:0];
}

- (void)stopAnimation
{
    [viewGL stopAnimation];
}

- (void)startAnimation
{
    [viewGL startAnimation];
}

-(void)clearUITouches
{
    [viewGL clearUITouches];
}

- (void)dealloc {
    [super dealloc];
}

- (void)request:(SKRequest *)request didFailWithError:(NSError *)error {
    NSLog(@"[store]didFailWithError");
    [request release];
    CiOSPlatform::getInstance()->failedStoreKitRequest();
}

- (void)requestDidFinish:(SKRequest *)request {
    NSLog(@"[store]requestDidFinish");
    [request release];
}

- (void)productsRequest:(SKProductsRequest *)request didReceiveResponse:(SKProductsResponse *)response {
  if([response.invalidProductIdentifiers count] > 0)
    {
      // アイテムIDが不正
      IClientRequest& cli = CPFInterface::getInstance().client();
      for (NSString* product_id in response.invalidProductIdentifiers)
        {
          const char* utf8_id = [product_id UTF8String];
          if (!utf8_id)
            {
              utf8_id = "";
            }
          size_t len = strlen(utf8_id) + 1;
          cli.controlEvent(IClientRequest::E_STORE_BAD_ITEMID,
                           0,
                           len,
                           (void*)utf8_id,
                           0,
                           0);
          NSLog(@"[store] invalid item id: %s.", utf8_id);
        }
    }

  // Platformを取得して処理を振り分ける.
  CiOSPlatform* Platform(CiOSPlatform::getInstance());
  if (Platform)
    {
      Platform->responseStoreKitProducts(response, self);
    }
}

- (void)finishStoreTransaction:(NSString *)receipt
{
	SKPaymentTransaction * transaction = [transactionDict objectForKey:receipt];
    if (transaction) {
        [SDKWrapper onPayment:transaction];
        [[KLBPlaygroundExtension sharedInstance] finishStoreTransaction:transaction];

        [[SKPaymentQueue defaultQueue] finishTransaction:transaction];
    
        [transactionDict removeObjectForKey:receipt];
    } else {
        NSLog(@"[store] missing transaction: %@.", receipt);
    }
}

- (void)paymentQueue:(SKPaymentQueue *)queue removedTransactions: (NSArray *)transactions {
  @synchronized(self) {
    [[NSUserDefaults standardUserDefaults] setBool: NO
                                             forKey:@"PaymentTransactionBool"];
    [[NSUserDefaults standardUserDefaults] synchronize];
  }
}

- (void)paymentQueue:(SKPaymentQueue *)queue updatedTransactions:(NSArray *)transactions {
    
    IClientRequest& cli = CPFInterface::getInstance().client();
    
    for(SKPaymentTransaction * transaction in transactions) {
        NSString * productId = transaction.payment.productIdentifier;
        const char * utf8_id = [productId UTF8String];
        size_t len = strlen(utf8_id) + 1;

        switch (transaction.transactionState) {
            case SKPaymentTransactionStatePurchasing: {
              // 購入処理中
              @synchronized(self){
                [[NSUserDefaults standardUserDefaults] setBool:YES
                                                        forKey:@"PaymentTransactionBool"];
                [[NSUserDefaults standardUserDefaults] synchronize];
              }
                cli.controlEvent(IClientRequest::E_STORE_PURCHASHING, 0, len, (void *)utf8_id, 0, 0);
                NSLog(@"[store] SKPaymentTransactionStatePurchasing");
                break;
            }
            case SKPaymentTransactionStatePurchased: {
                // 購入処理成功
                NSMutableDictionary * receiptDict = [NSMutableDictionary dictionary];

                // レシート情報を取得する (iOS 7 以降の App Store レシート)
                klb_assertNull([[[UIDevice currentDevice] systemVersion] floatValue] >= 7.0f, "unsupported os version");
                NSURL * receiptURL = [[NSBundle mainBundle] appStoreReceiptURL];
                NSData * receiptData = [NSData dataWithContentsOfURL:receiptURL];
                if (!receiptData) {
                    NSLog(@"[store] nil receipt try next startup");
                    break;
                }
                receiptDict[@"base64EncodedReceipt"] = [receiptData base64EncodedStringWithOptions:0];
                receiptDict[@"receiptAPIVersion"] = @"v2";
                receiptDict[@"transactionIdentifier"] = transaction.transactionIdentifier;

                NSData * data = [NSJSONSerialization dataWithJSONObject:receiptDict options:NSJSONWritingPrettyPrinted error:nil];
                NSString * receipt = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
                NSLog(@"[store] data: %@", data);
                NSLog(@"[store] receipt: %@", receipt);

                const char * utf8_receipt = [receipt UTF8String];
                NSLog(@"[store] utf8_receipt: %s", utf8_receipt);
                size_t len_receipt = strlen(utf8_receipt) + 1;
                NSLog(@"[store] size_t %lu", len_receipt);
            
                cli.controlEvent(IClientRequest::E_STORE_PURCHASHED, 0,
                                 len, (void *)utf8_id, len_receipt, (void *)utf8_receipt);

                [transactionDict setObject:transaction forKey:[NSString stringWithFormat:@"%s", utf8_receipt]];
                NSLog(@"[store] SKPaymentTransactionStatePurchased");
                break;
            }
            case SKPaymentTransactionStateFailed: {
              // 購入処理エラーもしくはキャンセル
              IClientRequest::EVENT_TYPE event = IClientRequest::E_STORE_FAILED;
              switch ([transaction.error code])
                {
                case SKErrorUnknown:
                  {
                    NSLog(@"[store] SKErrorUnknown");
                  }
                  break;
                case SKErrorClientInvalid:
                  {
                    NSLog(@"[store] SKErrorClientInvalid");
                  }
                  break;
                case SKErrorPaymentCancelled:
                  {
                    NSLog(@"[store] SKErrorPaymentCancelled");
                    CPFInterface::getInstance().platform().logging("[store] SKErrorPaymentCancelled");
                    event = IClientRequest::E_STORE_CANCELED;
                  }
                  break;
                case SKErrorPaymentInvalid:
                  {
                    NSLog(@"[store] SKErrorPaymentInvalid");
                  }
                  break;
                case SKErrorPaymentNotAllowed:
                  {
                    NSLog(@"[store] SKErrorPaymentNotAllowed");
                  }
                  break;
                case SKErrorStoreProductNotAvailable:
                  {
                    NSLog(@"[store] SKErrorStoreProductNotAvailable");
                  }
                  break;
                default:
                  {
                    NSLog(@"[store] Unknown error: %ld", (long)[transaction.error code]);
                  }
                  break;
                }
                cli.controlEvent(event, 0, len, (void *)utf8_id, 0, 0);
                [queue finishTransaction:transaction];
                break;
            }
            case SKPaymentTransactionStateRestored: {
                // アイテムのリストア(購入済みアイテムの再付与(再インストール等で最6初から持っている状態にすべき、など)完了
                NSLog(@"[store] SKPaymentTransactionStateRestored");
                cli.controlEvent(IClientRequest::E_STORE_RESTORE, 0, len, (void *)utf8_id, 0, 0);
                [queue finishTransaction:transaction];
                break;
            }
            case SKPaymentTransactionStateDeferred: {
                // 購入処理が保留中 (承認待ち等)
                NSLog(@"[store] SKPaymentTransactionStateDeferred");
                cli.controlEvent(IClientRequest::E_STORE_DEFERRED, 0, len, (void *)utf8_id, 0, 0);
                break;
            }
            default: break; // unreachable
        }
    }
}

- (void)paymentQueue:(SKPaymentQueue *)queue restoreCompletedTransactionsFailedWithError:(NSError *)error {
    // リストア失敗
    IClientRequest& cli = CPFInterface::getInstance().client();
    cli.controlEvent(IClientRequest::E_STORE_RESTORE_FAILED, 0, 0, 0, 0, 0);
}

- (void)paymentQueueRestoreCompletedTransactionsFinished:(SKPaymentQueue *)queue {
    // 全リストア終了
    IClientRequest& cli = CPFInterface::getInstance().client();
    cli.controlEvent(IClientRequest::E_STORE_RESTORE_COMPLETED, 0, 0, 0, 0, 0);
}

- (void)alertView:(UIAlertView *)alertView clickedButtonAtIndex:(NSInteger)buttonIndex {
    [[KLBPlaygroundExtension sharedInstance] afterCrashButtonClick];
}

- (NSUInteger)supportedInterfaceOrientations
{
    return UIInterfaceOrientationMaskLandscape;
}

- (BOOL)shouldAutorotate
{
    return YES;
}

- (void)mailComposeController:(MFMailComposeViewController *)controller didFinishWithResult:(MFMailComposeResult)result error:(NSError *)error
{
    [controller dismissViewControllerAnimated:YES completion:nil];
}

- (void)safariViewControllerDidFinish:(SFSafariViewController *)controller
{
    // KLab ID の画面が閉じられた
    ((CiOSPlatform&)CPFInterface::getInstance().platform()).onKLabIdResult(1, "");
}

- (UIRectEdge)preferredScreenEdgesDeferringSystemGestures
{
    return UIRectEdgeAll;
}
@end
