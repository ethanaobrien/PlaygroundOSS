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
//  EAGLView.m
//
//  based on Hello Triangle sample created by Dan Ginsburg on 6/13/09.
//

#import <QuartzCore/QuartzCore.h>
#import <OpenGLES/EAGLDrawable.h>
#import <AVFoundation/AVFoundation.h>
#import "EAGLView.h"
#include <OpenGLES/ES2/gl.h>

#import "BaseType.h"

#include "CPFInterface.h"
#include "CiOSPlatform.h"
#include <sys/time.h>
#include "CiOSSysResource.h"
#include "CKLBTouchEventUI.h"
#include "assert_klb.h"
#import "KLBPlaygroundExtension.h"

// A class extension to declare private methods
@interface EAGLView ()

@property (nonatomic, retain) EAGLContext *context;
@property (nonatomic, assign) NSTimer *animationTimer;

- (BOOL) createFramebuffer;
- (void) destroyFramebuffer;

@end


@implementation EAGLView

@synthesize context;
@synthesize animationTimer;
@synthesize animationInterval;

static float _mainScreenScale = -1.0f;

// You must implement this method
+ (Class)layerClass {
    return [CAEAGLLayer class];
}

+ (float)getScaleFactor {
    // 物理サイズを変動させる事は無い作りになっているので、キャッシュしておく
    if (_mainScreenScale < 0.0f) {
        CGFloat scale = 1.0f;
        if([[UIDevice currentDevice] userInterfaceIdiom] == UIUserInterfaceIdiomPhone) {
            // iPhone/iPod Retinaの場合は従来通りの挙動にする
            scale = [UIScreen mainScreen].scale;
        } else{
            // iPad Retinaモデルでの拡大処理によるGPU負荷を下げるために、xibのサイズ以上はOS制御のアクセラレータに任せる
            // タッチ領域との整合性を取るために、scaleの値を使う各所で同じ処理を行う
            scale = MIN([UIScreen mainScreen].scale, 1.0);
        }
        _mainScreenScale = (float)scale;
    }

    return _mainScreenScale;
}

//The GL view is stored in the nib file. When it's unarchived it's sent -initWithCoder:
- (id)initWithCoder:(NSCoder*)coder {

    if ((self = [super initWithCoder:coder])) {
        _isActive = NO;

        // Get the layer
        CAEAGLLayer *eaglLayer = (CAEAGLLayer *)self.layer;

        eaglLayer.contentsScale = [EAGLView getScaleFactor];

        eaglLayer.opaque = IS_OPAQUE_VIEW;
        eaglLayer.drawableProperties = [NSDictionary dictionaryWithObjectsAndKeys:
                                        [NSNumber numberWithBool:NO], kEAGLDrawablePropertyRetainedBacking,
                                        kEAGLColorFormatRGBA8, kEAGLDrawablePropertyColorFormat, nil];
#ifdef OPENGL2
        context = [[EAGLContext alloc] initWithAPI:kEAGLRenderingAPIOpenGLES2];
#else
        context = [[EAGLContext alloc] initWithAPI:kEAGLRenderingAPIOpenGLES1];
#endif
        if([context API] == kEAGLRenderingAPIOpenGLES2) {
            NSLog(@"API OpenGL ES 2.0");
        } else {
            NSLog(@"API OpenGL ES 1.1");
        }
        if (!context || ![EAGLContext setCurrentContext:context]) {
            [self release];
            return nil;
        }

        self.contentMode = UIViewContentModeCenter;
        self.multipleTouchEnabled = YES;
        self.userInteractionEnabled = YES;
        [[UIDevice currentDevice] beginGeneratingDeviceOrientationNotifications];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(keyboardWillShow:)
                                                     name:UIKeyboardWillShowNotification
                                                   object:nil];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(keyboardDidShow:)
                                                     name:UIKeyboardDidShowNotification
                                                   object:nil];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(keyboardDidHide:)
                                                     name:UIKeyboardDidHideNotification
                                                   object:nil];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(appWillResignActive)
                                                     name:UIApplicationWillResignActiveNotification
                                                   object:nil];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(appDidEnterBackground)
                                                     name:UIApplicationDidEnterBackgroundNotification
                                                   object:nil];

        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(appDidBecomeActive)
                                                     name:UIApplicationDidBecomeActiveNotification
                                                   object:nil];
        self.animationInterval = 1.0 / 60.0;
        isInitiated = false;
        {
            struct timeval tv;
            gettimeofday(&tv, NULL);
            timePrev = tv.tv_sec * 1000 + tv.tv_usec / 1000;
        }
        for(int i = 0; i < CKLBTouchEventUIMgr::MAX_TOUCH_POINT; i++) {
            pTouch[i] = 0;
        }
		touch_alloc_cursor = 0;
    }
    return self;
}





- (void)inputModeDidChanged {
}





- (void)drawView {
    if(!_isActive) return;

    [EAGLContext setCurrentContext:context];
    glBindFramebuffer(GL_FRAMEBUFFER, viewFramebuffer);

    // frame の更新を呼び出す
    {
        struct timeval tv;
        gettimeofday(&tv, NULL);
        timeInt = tv.tv_sec * 1000 + tv.tv_usec / 1000;
    }
    int deltaT = (timePrev) ? (timeInt - timePrev) : 1 ;   // 前回フレームからの経過時間
    timePrev = timeInt;

    // glViewport(0, 0, self.frame.size.width, self.frame.size.height);
    // プラットフォームインタフェースのreferenceを取得
    bContinue = (Boolean)CPFInterface::getInstance().client().frameFlip(deltaT);

    glBindRenderbuffer(GL_RENDERBUFFER, viewRenderbuffer);
    [context presentRenderbuffer:GL_RENDERBUFFER];
}





// アプリ内課金が制限されている場合はその旨を表示する
- (BOOL)alertIfPaymentRestricted {
    BOOL canMakePayments = [SKPaymentQueue canMakePayments];
    if(!canMakePayments) {
        IClientRequest& client = CPFInterface::getInstance().client();
        u32 charCount = 0;
        char title[1000];
        char message[1000];
        char ok[50];
        NSString * nsTitle = client.getString(title, sizeof(title), "ENG_IOS_PAYMENT_TITLE", &charCount, "課金制限")
            ? [NSString stringWithString:[NSString stringWithCString:title encoding:NSUTF8StringEncoding]] : nil;
        NSString * nsMessage = client.getString(message, sizeof(message), "ENG_IOS_PAYMENT_MSG", &charCount, "設定によりアプリ内課金が制限されています。")
            ? [NSString stringWithString:[NSString stringWithCString:message encoding:NSUTF8StringEncoding]] : nil;
        NSString * nsOk = client.getString(ok, sizeof(ok), "ENG_IOS_OK", &charCount, "OK")
            ? [NSString stringWithString:[NSString stringWithCString:ok encoding:NSUTF8StringEncoding]] : nil;

        UIAlertView * alert = [[UIAlertView alloc] initWithTitle:nsTitle
                                                         message:nsMessage
                                                        delegate:nil
                                               cancelButtonTitle:nil
                                               otherButtonTitles:nsOk, nil];
        [alert show];
        [alert release];
    }
    return canMakePayments;
}





- (void)layoutSubviews {
    [EAGLContext setCurrentContext:context];

    NSBundle* mainBundle;
    mainBundle = [NSBundle mainBundle];

    if(!isInitiated) {
        [self destroyFramebuffer];
        [self createFramebuffer];
//        [self Init];    // iOS ではフレームバッファ等を作った後でなければシェーダの作成に失敗するらしい。

        CiOSSysResource& sysRes = CiOSSysResource::getInstance();
        sysRes.requestDevID();

        // ゲーム初期化シーケンス
        // 起動関数を呼ぶ前に、インタフェースにStrategyを登録する必要がある。
        CiOSPlatform * pPlatform = new CiOSPlatform(viewCtrl, self, [EAGLView getScaleFactor]);
        CPFInterface& pfif = CPFInterface::getInstance();
        pfif.setPlatformRequest(pPlatform);
        pPlatform->init();

        char devID[256];
        pPlatform->getDevID(devID, sizeof(devID));
        pPlatform->addExtMsg("DID", devID, false);

        // 起動関数を呼ぶ
        GameSetup();    // ゲーム起動関数。この中で CPFStrategy インスタンスの生成と登録を行う。
        pfif.client().setScreenInfo(false, backingWidth, backingHeight);
        pfif.client().setFilePath(/* mainBundle.bundlePath.UTF8String */ 0);      // CGame由来
        pfif.client().initGame();
        
        // FPS設定
//        NSTimeInterval fps = pfif.client().getFrameTime() / 1000.0f;
//        [self setAnimationInterval:fps];

        [self alertIfPaymentRestricted];

        isInitiated = true;
        bContinue = TRUE;

        [[KLBPlaygroundExtension sharedInstance] afterInitialize];
    }
    [self drawView];
}





- (BOOL)createFramebuffer {

    glGenFramebuffers(1, &viewFramebuffer);
    glGenRenderbuffers(1, &viewRenderbuffer);

    glBindFramebuffer(GL_FRAMEBUFFER, viewFramebuffer);
    glBindRenderbuffer(GL_RENDERBUFFER, viewRenderbuffer);
    [context renderbufferStorage:GL_RENDERBUFFER fromDrawable:(CAEAGLLayer*)self.layer];
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, viewRenderbuffer);

    glGetRenderbufferParameteriv(GL_RENDERBUFFER, GL_RENDERBUFFER_WIDTH, &backingWidth);
    glGetRenderbufferParameteriv(GL_RENDERBUFFER, GL_RENDERBUFFER_HEIGHT, &backingHeight);

    if (USE_DEPTH_BUFFER) {
        glGenRenderbuffers(1, &depthRenderbuffer);
        glBindRenderbuffer(GL_RENDERBUFFER, depthRenderbuffer);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT16, backingWidth, backingHeight);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, depthRenderbuffer);
    }

    if(glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        NSLog(@"failed to make complete framebuffer object %x", glCheckFramebufferStatus(GL_FRAMEBUFFER));
        klb_assertAlways("Failed to createFrameBuffer");
        return NO;
    }

    return YES;
}


- (void)destroyFramebuffer {

    glDeleteFramebuffers(1, &viewFramebuffer);
    viewFramebuffer = 0;
    glDeleteRenderbuffers(1, &viewRenderbuffer);
    viewRenderbuffer = 0;

    if(depthRenderbuffer) {
        glDeleteRenderbuffers(1, &depthRenderbuffer);
        depthRenderbuffer = 0;
    }
}

- (int) getTouchID:(UITouch *)touch :(Boolean)is_alloc {
    int i;
	if (touch) {
		// 既に割りてられていたら、そのIDを返す
		for(i = 0; i < CKLBTouchEventUIMgr::MAX_TOUCH_POINT; i++) {
			if(pTouch[i] == touch) return i;
		}
		if(is_alloc) {
			// 割り当てられていなければ、開いている場所のIDを返す
			for(i = 0; i < CKLBTouchEventUIMgr::MAX_TOUCH_POINT; i++) {
				int cursor = (i + touch_alloc_cursor) % CKLBTouchEventUIMgr::MAX_TOUCH_POINT;
				if (pTouch[cursor] == 0) {
					touch_alloc_cursor = (cursor + 1) % CKLBTouchEventUIMgr::MAX_TOUCH_POINT;
					return cursor;
				}
            }
        }
    }
    // 割当に失敗
    return -1;
}

- (void)touchesBegan:(NSSet *)touches withEvent:(UIEvent *)event {
    // use just first instance
    for (UITouch *touch in touches) {
        unsigned int id = [self getTouchID:touch:true];
		// 割当不可能な場合は無視 ( < 0 || >= MaxTouch with unsigned)
        if(id >= CKLBTouchEventUIMgr::MAX_TOUCH_POINT)
        {
            CPFInterface::getInstance().platform().logging("!!! touchesBegan : i>=MAX_TOUCH");
            continue;
        }
        pTouch[id] = touch;
        CGPoint location = [touch locationInView:self];
        CPFInterface::getInstance().client().inputPoint(id, IClientRequest::I_CLICK,
			location.x * [EAGLView getScaleFactor],
			location.y * [EAGLView getScaleFactor]);
    }
}

- (void)touchesMoved:(NSSet *)touches withEvent:(UIEvent *)event {
    // use just first instance
    for (UITouch *touch in touches) {
        unsigned int id = [self getTouchID:touch:false];
		// 割当不可能な場合は無視 ( < 0 || >= MaxTouch with unsigned)
        if(id >= CKLBTouchEventUIMgr::MAX_TOUCH_POINT)
        {
            CPFInterface::getInstance().platform().logging("!!! touchesMoved : i>=MAX_TOUCH");
            continue;
        }
        CGPoint location = [touch locationInView:self];
		CPFInterface::getInstance().client().inputPoint(id, IClientRequest::I_DRAG,
														location.x * [EAGLView getScaleFactor],
														location.y * [EAGLView getScaleFactor]);
    }
}

- (void)releaseTouch:(unsigned int)id :(const char *)caller
{
	if(id >= CKLBTouchEventUIMgr::MAX_TOUCH_POINT) {
		CPFInterface::getInstance().platform().logging("!!! %s : (i=%du)>=MAX_TOUCH ", caller, id);
		return;
	}

	@synchronized(self) {
		UITouch * touch = pTouch[id];

		if(!touch) return;

		CGPoint location = [touch locationInView:self];

		CPFInterface::getInstance().client().inputPoint(id, IClientRequest::I_RELEASE,
														location.x * [EAGLView getScaleFactor],
														location.y * [EAGLView getScaleFactor]);
		pTouch[id] = 0;
	}
}

- (void)touchesEnded:(NSSet *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) {
        unsigned int id = [self getTouchID:touch:false];
		[self releaseTouch:id:"touchesEnded"];
    }
}

- (void)touchesCancelled:(NSSet *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) {
        unsigned int id = [self getTouchID:touch:false];
		[self releaseTouch:id:"touchesCancelled"];
    }
}

- (void)clearUITouches {
	// 全てのタッチがキャンセルされたことをクライアントに通知する
	// lua側がタッチIDのステートをハンドリングしてる場合、ここで通知しないと浮いてしまうため
	for(int i = 0; i < CKLBTouchEventUIMgr::MAX_TOUCH_POINT; i++) {
		if (pTouch[i] != 0) {
			[self releaseTouch:i:"clearUiTouches"];
		}
	}
    memset(pTouch,
           0,
           sizeof(UITouch*) * CKLBTouchEventUIMgr::MAX_TOUCH_POINT);
}

- (void)startAnimation {

    self.animationTimer = [NSTimer scheduledTimerWithTimeInterval:animationInterval target:self selector:@selector(drawView) userInfo:nil repeats:YES];
}


- (void)stopAnimation {
    self.animationTimer = nil;
}


- (void)setAnimationTimer:(NSTimer *)newTimer {
    [animationTimer invalidate];
    animationTimer = newTimer;
}


- (void)setAnimationInterval:(NSTimeInterval)interval {

    animationInterval = interval;
    if (animationTimer) {
        [self stopAnimation];
        [self startAnimation];
    }
}


- (void)dealloc {

    [self stopAnimation];

    CPFInterface::getInstance().client().finishGame(false);

    if ([EAGLContext currentContext] == context) {
        [EAGLContext setCurrentContext:nil];
    }

    [context release];
    [super dealloc];
}

- (void)setTimePrev:(CFTimeInterval)value
{
    timePrev = value;
}

- (void)setViewController:(UIViewController<UIAlertViewDelegate,SKProductsRequestDelegate,SKPaymentTransactionObserver,MFMailComposeViewControllerDelegate,SFSafariViewControllerDelegate> *)viewController {
    viewCtrl = viewController;
}

- (void)textTouchDown:(id)sender {
    UITextField *theField = (UITextField *)sender;
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetField(theField);
    if(pWidget) pWidget->setTouch(true);    // TouchDown

    UITextView *theView = (UITextView *)sender;
    pWidget = CiOSTextWidget::searchWidgetView(theView);
    if(pWidget) pWidget->setTouch(true);    // TouchDown
}

- (void)textTouchUp:(id)sender {
    UITextField *theField = (UITextField *)sender;
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetField(theField);
    if(pWidget) pWidget->setTouch(false);    // TouchUp

    UITextView *theView = (UITextView *)sender;
    pWidget = CiOSTextWidget::searchWidgetView(theView);
    if(pWidget) pWidget->setTouch(false);    // TouchUp
}

// テキストフィールドを編集する直後に呼ばれる
- (void)textFieldDidBeginEditing:(UITextField *)textField {
    targetTextField = textField;
}

// テキストフィールドが編集終了する直後に呼ばれる
- (void)textFieldDidEndEditing:(UITextField *)textField {
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetField(textField);
    CiOSTextWidget::setAllVisible(true);
    if(pWidget) {
        textField.font = pWidget->getFont();
        pWidget->size_recovery();
    }
    targetTextField = nil;
}

- (BOOL)textField:(UITextField *)textField shouldChangeCharactersInRange:(NSRange)range replacementString:(NSString *)string {
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetField(textField);
    int maxlen = pWidget->getMax();
    NSMutableString * text = [[ textField.text mutableCopy] autorelease];
    [text replaceCharactersInRange:range withString:string];
    const char * utf8string = [string UTF8String];

    // 基本的に7bitASCIIは常に許可するが、IWidget::TXCH_UTF8が0の場合は最上位bitが1の文字が含まれていないことをチェックする
    int chartype = pWidget->getCharType();
    if(!(chartype & IWidget::TXCH_UTF8)) {
        for (const char * ptr = utf8string; *ptr; ptr++) {
            if(*ptr & 0x80) return NO;
        }
    }

    return (!maxlen) || ([text length] <= maxlen);
}

// textfieldでdoneが入力されたらキーボードを終了
- (BOOL)textFieldShouldReturn:(UITextField *)textField {
    [textField resignFirstResponder];
    return YES;
}

// 編集終了時に呼ばれる
- (void)textViewDidEndEditing: (UITextView*) textView {
    [textView setNeedsDisplay];
    // pause解除
    CPFInterface::getInstance().client().pauseGame(false);
}

// テキストビューを編集する直後に呼ばれれる
-(BOOL)textViewShouldBeginEditing:(UITextView*)textView {
    [textView setNeedsDisplay];
    targetTextView = textView;
    return YES;
}

// テキストビューが編集終了する直後に呼ばれる
-(BOOL)textViewShouldEndEditing:(UITextView*)textView {
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetView(textView);
    CiOSTextWidget::setAllVisible(true);
    if(pWidget) {
        //textView.font = pWidget->getFont();
        const char * c_fontname = pWidget->getFontName();
        NSString * fontname = (c_fontname) ? [[NSString alloc] initWithUTF8String:c_fontname] : nil;
        if(targetTextField)
        {
            if( pWidget->getFont() ) {
                targetTextField.font = pWidget->getFont();
            } else {
                targetTextField.font = (fontname) ? [UIFont fontWithName:fontname size:16] : [UIFont systemFontOfSize:16];
            }
        }
        else if( targetTextView )
        {
            if( pWidget->getFont() ) {
                targetTextView.font = pWidget->getFont();
            } else {
                targetTextView.font = (fontname) ? [UIFont fontWithName:fontname size:16] : [UIFont systemFontOfSize:16];
            }
        }
        pWidget->size_recovery();
    }
    targetTextView = nil;
    return YES;
}

- (BOOL)textView:(UITextView *)textView shouldChangeTextInRange:(NSRange)range replacementText:(NSString *)text {
    CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetView(textView);
    int maxlen = pWidget->getMax();
    NSMutableString * string = [[ textView.text mutableCopy] autorelease];
    [string replaceCharactersInRange:range withString:text];
    const char * utf8string = [text UTF8String];

    // 基本的に7bitASCIIは常に許可するが、IWidget::TXCH_UTF8が0の場合は最上位bitが1の文字が含まれていないことをチェックする
    int chartype = pWidget->getCharType();
    if(!(chartype & IWidget::TXCH_UTF8)) {
        for (const char * ptr = utf8string; *ptr; ptr++) {
            if(*ptr & 0x80) return NO;
        }
    }

    // textviewで改行コードが入力された場合はキーボードを終了
    if ([text isEqualToString:@"\n"]) {
        [textView resignFirstResponder];
        return NO;
    }

    return (!maxlen) || ([string length] <= maxlen);
}

// 編集終了時に呼ばれる
// サードパーティがTextViewのdelegateを再登録した場合はtextViewDidEndEditingが呼ばれない事があるので、
// 通知センターでもポーズを解除する。
- (void)keyboardDidHide:(NSNotification*)note {
    CPFInterface::getInstance().client().pauseGame(false);
}

- (void)keyboardWillShow:(NSNotification*)note {
    [self clearUITouches];
    if(!_isActive) return;

    keyboardFrameEnd = [[note.userInfo objectForKey:UIKeyboardFrameEndUserInfoKey] CGRectValue];
    if(targetTextField)
    {
        // テキストフィールドの場合
        CiOSTextWidget * pWidget = CiOSTextWidget::searchWidgetField(targetTextField);
        CiOSTextWidget::setAllVisible(false);
        targetTextField.hidden = NO;

        float scale = [EAGLView getScaleFactor];
        const char * c_fontname = pWidget->getFontName();
        NSString * fontname = (c_fontname) ? [[NSString alloc] initWithUTF8String:c_fontname] : nil;
        targetTextField.font = (fontname) ? [UIFont fontWithName:fontname size:32] : [UIFont systemFontOfSize:32];
        // 本来なら回転をみるべきだが・・・キーボードって画面の半部以上占領しないはず(あくまではず)なのでちっちゃい方を画面サイズから引く
        CGFloat min = (keyboardFrameEnd.size.width > keyboardFrameEnd.size.height) ? keyboardFrameEnd.size.height : keyboardFrameEnd.size.width;
        targetTextField.frame = CGRectMake(0,
                                           0,
                                           (backingWidth / scale),
                                           (backingHeight / scale) - min);
    }
    else if(targetTextView)
    {
        // テキストビューの場合
        CiOSTextWidget::setAllVisible(false);
        targetTextView.hidden = NO;

        float scale = [EAGLView getScaleFactor];
        // キーボードの上にテキストビューを載せる
        CGFloat visibleHeight = (backingHeight / scale) - MIN(keyboardFrameEnd.size.width, keyboardFrameEnd.size.height);
        float y = visibleHeight - targetTextView.frame.size.height;
        y = MAX(y, 0.0f);
        float width = backingWidth;
        CGFloat x = 0;
        if(CPFInterface::getInstance().platform().isSafeAreaScreen()) {
            // セーフエリアのある端末では 16:9 の範囲に収める
            float safeWidth = backingHeight * 16.0f / 9.0f;
            if(safeWidth < width) {
                x = (backingWidth - safeWidth) / (scale * 2);
                width = safeWidth;
            }
        }
        targetTextView.frame = CGRectMake(x,
                                          y,
                                          (width / scale) - 1.0f,
                                          targetTextView.frame.size.height);
    }
}

- (void)keyboardDidShow:(NSNotification*)note {
    if(!_isActive) return;

    if(targetTextView)
    {
        targetTextView.hidden = NO;
        NSUInteger length = [targetTextView.text length];
        [targetTextView setSelectedRange:NSMakeRange(length, 0)];
        // pause開始
        CPFInterface::getInstance().client().pauseGame(true);
    }
}

- (void)appWillResignActive {
    _isActive = NO;
    glFinish();
}

- (void)appDidEnterBackground {
    glFinish();
}

- (void)appDidBecomeActive {
    _isActive = YES;
}

- (UIViewController<UIAlertViewDelegate,SKProductsRequestDelegate,SKPaymentTransactionObserver,MFMailComposeViewControllerDelegate,SFSafariViewControllerDelegate> *)getViewController {
    return viewCtrl;
}

@end
