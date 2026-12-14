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

#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#import <OpenGLES/EAGL.h>
#import <OpenGLES/ES2/gl.h>
#import <OpenGLES/ES2/glext.h>
#include "ImplementationMovie.h"
#include "CAndroidPathConv.h"

#define ONE_FRAME_DURATION 0.03

@interface MovieManager : NSObject <AVPlayerItemOutputPullDelegate>
{
	int							m_width;
	int							m_height;
	CVPixelBufferRef			pixelBufferRef;
	AVPlayer*					_player;
	dispatch_queue_t			_myVideoOutputQueue;
	CADisplayLink*				displayLink;
	AVPlayerItemVideoOutput*	videoOutput;
	BOOL						isLoop;
	BOOL						isPlay;
}

- (id)initWithPath:(const char*)path width:(int)width height:(int)height;
- (CVPixelBufferRef)getPixelBufferRef;
- (void)setPlay;
- (void)setPause;
- (void)resetLoop;
- (int)getWidth;
- (int)getHeight;

@end

@implementation MovieManager

- (void)dealloc
{
	[displayLink removeFromRunLoop:[NSRunLoop currentRunLoop] forMode:NSDefaultRunLoopMode];
	dispatch_sync(_myVideoOutputQueue, ^{
	});
	if(pixelBufferRef) {
		CFRelease(pixelBufferRef);
		pixelBufferRef = NULL;
	}
	dispatch_release(_myVideoOutputQueue);
	[[_player currentItem] removeOutput:videoOutput];
	[videoOutput setDelegate:nil queue:nil];
	[videoOutput release];
	[_player pause];
	[_player release];
	[super dealloc];
}

- (id)initWithPath:(const char*)path width:(int)width height:(int)height
{
	isPlay = NO;
	self = [super init];
	if(self) {
		const char* fullPath = CKLBPathConv::getInstance().fullpath(path);
		NSURL* url = [NSURL fileURLWithPath:[NSString stringWithUTF8String:fullPath]];
		delete[] fullPath;

		m_width		= width;
		m_height	= height;
		if(width == -1 || height == -1) {
			AVURLAsset* asset = [AVURLAsset URLAssetWithURL:url options:nil];
			AVAssetTrack* track = [[asset tracksWithMediaType:AVMediaTypeVideo] objectAtIndex:0];
			CGSize size = [track naturalSize];
			m_width		= size.width;
			m_height	= size.height;
		}

		AVPlayerItem* item = [AVPlayerItem playerItemWithURL:url];
		_player = [[AVPlayer alloc] initWithPlayerItem:item];
		[[_player currentItem] removeOutput:videoOutput];
		[_player setActionAtItemEnd:AVPlayerActionAtItemEndNone];

		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(playerItemReachEnd:)
													 name:AVPlayerItemDidPlayToEndTimeNotification
												   object:[_player currentItem]];
		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(appWillResignActive)
													 name:UIApplicationWillResignActiveNotification
												   object:nil];
		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(appDidBecomeActive)
													 name:UIApplicationDidBecomeActiveNotification
												   object:nil];

		dispatch_async(dispatch_get_main_queue(), ^{
			[item addOutput:videoOutput];
			[videoOutput requestNotificationOfMediaDataChangeWithAdvanceInterval:ONE_FRAME_DURATION];
			[_player play];
			isPlay = YES;
		});

		NSDictionary* pixBuffAttributes = @{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_32BGRA)};
		videoOutput = [[AVPlayerItemVideoOutput alloc] initWithPixelBufferAttributes:pixBuffAttributes];
		_myVideoOutputQueue = dispatch_queue_create("myVideoOutputQueue", NULL);
		[videoOutput setDelegate:self queue:_myVideoOutputQueue];

		displayLink = [CADisplayLink displayLinkWithTarget:self selector:@selector(displayLinkCallback:)];
		[displayLink addToRunLoop:[NSRunLoop currentRunLoop] forMode:NSDefaultRunLoopMode];

		isLoop = YES;
	}
	return self;
}

- (void)appWillResignActive
{
	if(isPlay) {
		[_player pause];
	}
}

- (void)appDidBecomeActive
{
	if(isPlay) {
		[_player play];
	}
}

- (void)playerItemReachEnd:(NSNotification*)notification
{
	[[_player currentItem] seekToTime:kCMTimeZero];
	if(isLoop) {
		[_player play];
		isPlay = YES;
	} else {
		[_player pause];
		isPlay = NO;
	}
}

- (CVPixelBufferRef)getPixelBufferRef
{
	return pixelBufferRef;
}

- (void)setPlay
{
	if(!isPlay) {
		[_player play];
		isPlay = YES;
	}
}

- (void)setPause
{
	if(isPlay) {
		[_player pause];
		isPlay = NO;
	}
}

- (void)resetLoop
{
	isLoop = !isLoop;
}

- (void)displayLinkCallback:(CADisplayLink*)sender
{
	CMTime outputItemTime = kCMTimeInvalid;

	CFTimeInterval nextVSync = [sender timestamp] + [sender duration];
	outputItemTime = [videoOutput itemTimeForHostTime:nextVSync];

	if([videoOutput hasNewPixelBufferForItemTime:outputItemTime]) {
		if(pixelBufferRef) {
			CFRelease(pixelBufferRef);
			pixelBufferRef = NULL;
		}
		pixelBufferRef = [videoOutput copyPixelBufferForItemTime:outputItemTime itemTimeForDisplay:NULL];
	}
}

- (void)outputMediaDataWillChange:(AVPlayerItemOutput*)sender
{
}

- (void)outputSequenceWasFlushed:(AVPlayerItemOutput*)output
{
}

- (int)getWidth
{
	return m_width;
}

- (int)getHeight
{
	return m_height;
}

@end

ImplementationMovie::ImplementationMovie()
: m_textureName(0)
, m_width(0)
, m_height(0)
, m_infoReady(false)
, m_frameReady(false)
{
}

ImplementationMovie::~ImplementationMovie()
{
	if(m_textureCache) {
		CFRelease(m_textureCache);
	}
	[m_movieManager release];
}

bool
ImplementationMovie::init(const char* url, s32 width, s32 height)
{
	m_textureName	= 0;
	m_uv[0]			= 0.0f;
	m_uv[1]			= 0.0f;
	m_uv[2]			= 1.0f;
	m_uv[3]			= 1.0f;
	m_infoReady		= true;
	m_frameReady	= false;
	m_texture		= NULL;
	m_pixelBuffer	= NULL;

	m_movieManager	= [[MovieManager alloc] initWithPath:url width:width height:height];
	m_width			= [m_movieManager getWidth];
	m_height		= [m_movieManager getHeight];

	CVReturn err = CVOpenGLESTextureCacheCreate(kCFAllocatorDefault, NULL, [EAGLContext currentContext], NULL, &m_textureCache);
	if(err) {
		NSLog(@"Error at CVOpenGLESTextureCacheCreate %d", err);
	}
	return true;
}

bool
ImplementationMovie::isFrameReady()
{
	m_pixelBuffer = [m_movieManager getPixelBufferRef];
	m_frameReady = (m_pixelBuffer != NULL);
	return m_frameReady;
}

bool
ImplementationMovie::isInfoReady()
{
	return m_infoReady;
}

void
ImplementationMovie::refreshTexture(u32* textureName)
{
	if(m_pixelBuffer) {
		if(m_texture) {
			CFRelease(m_texture);
			m_texture = NULL;
		}
		CVOpenGLESTextureCacheFlush(m_textureCache, 0);

		CVReturn err = CVOpenGLESTextureCacheCreateTextureFromImage(kCFAllocatorDefault, m_textureCache, m_pixelBuffer, NULL,
																	GL_TEXTURE_2D, GL_RGBA, m_width, m_height,
																	GL_BGRA_EXT, GL_UNSIGNED_BYTE, 0, &m_texture);
		if(err) {
			NSLog(@"Error at CVOpenGLESTextureCacheCreateTextureFromImage %d", err);
		}
		m_textureName = CVOpenGLESTextureGetName(m_texture);
		glBindTexture(GL_TEXTURE_2D, m_textureName);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	}
}

u32
ImplementationMovie::getTextureTarget()
{
	return CVOpenGLESTextureGetTarget(m_texture);
}

u32
ImplementationMovie::getTextureName()
{
	return m_textureName;
}

void
ImplementationMovie::getUV(float* uv)
{
	uv[0] = m_uv[0];
	uv[1] = m_uv[1];
	uv[2] = m_uv[2];
	uv[3] = m_uv[3];
}

void
ImplementationMovie::getSize(s32* size)
{
	size[0] = m_width;
	size[1] = m_height;
}

void
ImplementationMovie::update()
{
}

void
ImplementationMovie::setPlay()
{
	[m_movieManager setPlay];
}

void
ImplementationMovie::setPause()
{
	[m_movieManager setPause];
}

void
ImplementationMovie::resetLoop()
{
	[m_movieManager resetLoop];
}
