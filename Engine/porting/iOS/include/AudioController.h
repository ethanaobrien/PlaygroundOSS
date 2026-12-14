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
//  AudioController.h
//
//  RemoteIO output of the sound engine (KLBOpenSLNewEngine): the engine
//  mixes into the buffers the I/O unit asks for.
//

#import <Foundation/Foundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <AVFoundation/AVFoundation.h>

@interface AudioController : NSObject {
	AudioUnit	bqoutUnit;
	BOOL		_audioChainIsBeingReconstructed;
	UInt32		_sampleCount;
	UInt32		_frequency;
}

@property (nonatomic, assign) BOOL muteAudio;
@property (nonatomic, assign, readonly) BOOL audioChainIsBeingReconstructed;
@property (nonatomic, assign) UInt32 sampleCount;
@property (nonatomic, assign) UInt32 frequency;

+ (AudioController*)sharedInstance;

- (BOOL)setupAudioChain;
- (void)resetInterruptionFlg;
- (BOOL)isOtherAudioPlaying;
- (OSStatus)startIOUnit;
- (OSStatus)stopIOUnit;

@end
