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
//  AudioController.mm
//
//  iOS platform half of KLBOpenSLNewEngine: the engine mixes into the
//  buffers of a RemoteIO unit (instead of an OpenSL buffer queue), and its
//  worker runs on a dispatch timer.
//

#import "AudioController.h"
#include "CAXException.h"
#include "KLBOpenSLNewEngine.h"

KLBOpenSLNewEngine* g_platformAudioEngine;
u32 g_platformBufferIndex;

static OSStatus performRender(void*						inRefCon,
							  AudioUnitRenderActionFlags*	ioActionFlags,
							  const AudioTimeStamp*		inTimeStamp,
							  UInt32					inBusNumber,
							  UInt32					inNumberFrames,
							  AudioBufferList*			ioData)
{
	KLBOpenSLNewEngine* engine = KLBOpenSLNewEngine::getInstance();

	engine->beginPlatformCallback();
	engine->m_workerAcknowledged = true;
	u16 samples = ioData->mBuffers[0].mDataByteSize / 4;
	if (engine->m_workerEnabled) {
		g_platformAudioEngine->renderAudio(
			(s16*)ioData->mBuffers[0].mData, samples);
		++g_platformBufferIndex;
		engine->prepareOutputBuffer();
	} else {
		engine->m_workerWaiting = true;
	}
	engine->m_workerAcknowledged = false;
	return noErr;
}

@interface AudioController ()
@property (nonatomic, assign) BOOL isInterrupted;
@end

@implementation AudioController

+ (AudioController*)sharedInstance
{
	static AudioController* sharedInstance = nil;
	static dispatch_once_t onceToken;
	dispatch_once(&onceToken, ^{
		sharedInstance = [[self alloc] init];
	});
	return sharedInstance;
}

- (void)interruption:(NSNotification*)notification
{
	NSInteger type = [[[notification userInfo] valueForKey:AVAudioSessionInterruptionTypeKey] integerValue];
	switch (type) {
	case AVAudioSessionInterruptionTypeBegan:
		{
			NSLog(@"TEST_AUDIO : Audio Session Interruption began.");
			_isInterrupted = YES;
			// Sound effects playing now are cut, not resumed later.
			for (int i = 0; i < 32; ++i) {
				KLBOpenSLVoice& voice = g_platformAudioEngine->m_voices[i];
				if (voice.m_lifecycleState == 1 && voice.m_asset->m_isSE) {
					voice.m_lifecycleState = 2;
				}
			}
			g_platformAudioEngine->setPositionQuery(1);
		}
		break;
	case AVAudioSessionInterruptionTypeEnded:
		{
			NSLog(@"TEST_AUDIO : Audio Session Interruption ended.");
			AudioController* controller = [AudioController sharedInstance];
			[controller stopIOUnit];
			[controller startIOUnit];
		}
		break;
	default:
		NSLog(@"Audio Session Interruption Notification case default.");
		break;
	}
}

- (void)handleRouteChange:(NSNotification*)notification
{
	UInt8 reasonValue = [[notification.userInfo valueForKey:AVAudioSessionRouteChangeReasonKey] intValue];
	if (reasonValue == AVAudioSessionRouteChangeReasonCategoryChange) {
		[[AVAudioSession sharedInstance] setActive:YES error:nil];
	}
}

- (void)handleMediaServerReset:(NSNotification*)notification
{
	_audioChainIsBeingReconstructed = YES;

	usleep(25000);	// wait here for some time to ensure that we don't delete these objects while they are being accessed elsewhere

	// rebuild the audio chain
	[self stopIOUnit];
	[self setupIOUnit];
	[self startIOUnit];

	_audioChainIsBeingReconstructed = NO;
}

- (BOOL)setupAudioChain
{
	[self setupAudioSession];
	return [self setupIOUnit];
}

- (void)setupAudioSession
{
	_isInterrupted = NO;
	try {
		AVAudioSession* sessionInstance = [AVAudioSession sharedInstance];

		NSError* error = nil;
		[sessionInstance setCategory:AVAudioSessionCategoryPlayback error:&error];
		XThrowIfError((OSStatus)error.code, "couldn't set session's audio category");

		NSTimeInterval bufferDuration = .02;
		[sessionInstance setPreferredIOBufferDuration:bufferDuration error:&error];
		XThrowIfError((OSStatus)error.code, "couldn't set session's I/O buffer duration");

		[sessionInstance setPreferredSampleRate:44100 error:&error];
		XThrowIfError((OSStatus)error.code, "couldn't set session's preferred sample rate");

		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(handleRouteChange:)
													 name:AVAudioSessionRouteChangeNotification
												   object:sessionInstance];
		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(interruption:)
													 name:AVAudioSessionInterruptionNotification
												   object:nil];
		[[NSNotificationCenter defaultCenter] addObserver:self
												 selector:@selector(handleMediaServerReset:)
													 name:AVAudioSessionMediaServicesWereResetNotification
												   object:sessionInstance];

		[sessionInstance setCategory:AVAudioSessionCategorySoloAmbient error:&error];
		[sessionInstance setActive:YES error:&error];
		XThrowIfError((OSStatus)error.code, "couldn't set session active");
	}
	catch (...) {
	}
}

- (BOOL)setupIOUnit
{
	AudioComponentDescription desc;
	desc.componentType = kAudioUnitType_Output;
	desc.componentSubType = kAudioUnitSubType_RemoteIO;
	desc.componentManufacturer = kAudioUnitManufacturer_Apple;
	desc.componentFlags = 0;
	desc.componentFlagsMask = 0;

	AudioComponent comp = AudioComponentFindNext(NULL, &desc);
	AudioComponentInstanceNew(comp, &bqoutUnit);

	UInt32 one = 1;
	XThrowIfError(AudioUnitSetProperty(bqoutUnit, kAudioOutputUnitProperty_EnableIO, kAudioUnitScope_Output, 0, &one, sizeof(one)), "could not enable output on AURemoteIO");

	AURenderCallbackStruct renderCallback;
	renderCallback.inputProc = performRender;
	renderCallback.inputProcRefCon = NULL;

	AudioStreamBasicDescription ioFormat;
	ioFormat.mSampleRate		= [self frequency];
	ioFormat.mFormatID			= kAudioFormatLinearPCM;
	ioFormat.mFormatFlags		= kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked;
	ioFormat.mBytesPerPacket	= 4;
	ioFormat.mFramesPerPacket	= 1;
	ioFormat.mBytesPerFrame		= 4;
	ioFormat.mChannelsPerFrame	= 2;
	ioFormat.mBitsPerChannel	= 16;
	ioFormat.mReserved			= 0;

	UInt32 maxFramesPerSlice = [self sampleCount];
	AudioUnitSetProperty(bqoutUnit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &ioFormat, sizeof(ioFormat));
	AudioUnitSetProperty(bqoutUnit, kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0, &maxFramesPerSlice, sizeof(UInt32));

	UInt32 propSize = sizeof(UInt32);
	AudioUnitGetProperty(bqoutUnit, kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0, &maxFramesPerSlice, &propSize);
	[self setSampleCount:maxFramesPerSlice];

	AudioUnitSetProperty(bqoutUnit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Global, 0, &renderCallback, sizeof(renderCallback));

	AudioUnitInitialize(bqoutUnit);
	return YES;
}

- (void)resetInterruptionFlg
{
	_isInterrupted = NO;
}

- (BOOL)isOtherAudioPlaying
{
	return [[AVAudioSession sharedInstance] isOtherAudioPlaying];
}

- (OSStatus)startIOUnit
{
	if (g_platformAudioEngine) {
		if (_isInterrupted) {
			g_platformAudioEngine->resyncPendingAudio();
			[self resetInterruptionFlg];
		}
		g_platformAudioEngine->setPositionQuery(0);
	}
	NSError* error;
	[[AVAudioSession sharedInstance] setActive:YES error:&error];
	return AudioOutputUnitStart(bqoutUnit);
}

- (OSStatus)stopIOUnit
{
	OSStatus err = AudioOutputUnitStop(bqoutUnit);
	NSError* error;
	[[AVAudioSession sharedInstance] setActive:NO error:&error];
	return err;
}

@end

bool initializeOpenSLPlatform(KLBOpenSLNewEngine* engine) {
	if (g_platformAudioEngine) {
		return false;
	}
	g_platformAudioEngine = engine;
	engine->m_sampleRate = 44100;
	engine->m_mixBufferSamples = 2048;
	engine->m_outputInterface = NULL;

	AudioController* controller = [AudioController sharedInstance];
	[controller setSampleCount:engine->m_mixBufferSamples];
	[controller setFrequency:engine->m_sampleRate];
	if (![controller setupAudioChain]) {
		return false;
	}
	[controller startIOUnit];
	return true;
}

void KLBOpenSLNewEngine::onHeadsetActive() {
}

u32 KLBOpenSLNewEngine::getMixBufferSamples() const {
	return m_mixBufferSamples;
}

s32 KLBOpenSLNewEngine::workerThread(void*, void* data) {
	KLBOpenSLNewEngine* engine = static_cast<KLBOpenSLNewEngine*>(data);
	engine->m_workerEnabled = true;

	dispatch_queue_t queue = dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_HIGH, 0);
	dispatch_source_t timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
	dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 0), 15 * NSEC_PER_MSEC, 0);
	dispatch_source_set_event_handler(timer, ^{
		engine->processAudio();
	});
	dispatch_resume(timer);

	while (true) {
		usleep(1000000);
	}
}

void pauseOpenSLActivity(KLBOpenSLNewEngine*) {
	[[AudioController sharedInstance] stopIOUnit];
}

void resumeOpenSLActivity(KLBOpenSLNewEngine*) {
	[[AudioController sharedInstance] startIOUnit];
}

void shutdownOpenSLPlatform(KLBOpenSLNewEngine*) {
	[[AudioController sharedInstance] stopIOUnit];
}

void prepareOpenSLPlayback(bool soundEffect) {
	AudioController* controller = [AudioController sharedInstance];
	if (!soundEffect) {
		if (![controller isInterrupted] || [controller isOtherAudioPlaying]) {
			return;
		}
	}
	[controller stopIOUnit];
	[controller startIOUnit];
}

bool isOpenSLPlaybackBlocked() {
	return [[AudioController sharedInstance] isInterrupted];
}
