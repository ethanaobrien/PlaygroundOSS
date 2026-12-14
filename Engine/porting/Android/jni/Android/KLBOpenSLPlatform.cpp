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
#include <unistd.h>
#include "CAndroidRequest.h"
#include "KLBOpenSLAudioPlayer.h"
#include "KLBOpenSLNewEngine.h"

s16 g_platformBuffers[4][4800];
SLObjectItf g_platformEngineObject;
SLObjectItf g_platformOutputMixObject;
SLEngineItf g_platformEngine;
SLAndroidSimpleBufferQueueItf g_platformBufferQueue;
SLObjectItf g_platformPlayerObject;
SLPlayItf g_platformPlay;
SLVolumeItf g_platformVolume;
u32 g_platformBufferIndex;
static KLBOpenSLNewEngine* g_platformAudioEngine;
static const size_t PLATFORM_BUFFER_BYTES = 4800;

void platformBufferQueueCallback(
	SLAndroidSimpleBufferQueueItf queue, void*)
{
	if (!g_platformAudioEngine || queue != g_platformBufferQueue) {
		return;
	}

	g_platformAudioEngine->beginPlatformCallback();
	g_platformAudioEngine->m_workerAcknowledged = true;
	if (g_platformAudioEngine->m_workerEnabled) {
		g_platformAudioEngine->prepareOutputBuffer();

		(*queue)->Enqueue(
			queue,
			g_platformBuffers[(g_platformBufferIndex + 3) & 3],
			g_platformAudioEngine->m_mixBufferSamples * 4);

		g_platformAudioEngine->renderAudio(
			g_platformBuffers[g_platformBufferIndex & 3],
			g_platformAudioEngine->m_mixBufferSamples);
		++g_platformBufferIndex;
	} else {
		g_platformAudioEngine->m_workerWaiting = true;
	}
	g_platformAudioEngine->m_workerAcknowledged = false;
}

u32 KLBOpenSLNewEngine::getMixBufferSamples() const {
	return m_mixBufferSamples;
}

bool initializeOpenSLPlatform(KLBOpenSLNewEngine* engine) {
	if (g_platformAudioEngine) {
		return false;
	}
	g_platformAudioEngine = KLBOpenSLNewEngine::getInstance();
	engine->m_mixBufferSamples =
		CAndroidRequest::getInstance()->getOptimalAudioSamples();

	slCreateEngine(
		&g_platformEngineObject, 0, NULL, 0, NULL, NULL);
	(*g_platformEngineObject)->Realize(
		g_platformEngineObject, SL_BOOLEAN_FALSE);
	(*g_platformEngineObject)->GetInterface(
		g_platformEngineObject, SL_IID_ENGINE, &g_platformEngine);
	(*g_platformEngine)->CreateOutputMix(
		g_platformEngine, &g_platformOutputMixObject, 0, NULL, NULL);
	(*g_platformOutputMixObject)->Realize(
		g_platformOutputMixObject, SL_BOOLEAN_FALSE);

	SLDataLocator_AndroidSimpleBufferQueue bufferQueueLocator = {
		SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE, 2
	};
	SLDataFormat_PCM pcmFormat = {
		SL_DATAFORMAT_PCM,
		2,
		SL_SAMPLINGRATE_44_1,
		SL_PCMSAMPLEFORMAT_FIXED_16,
		SL_PCMSAMPLEFORMAT_FIXED_16,
		SL_SPEAKER_FRONT_LEFT | SL_SPEAKER_FRONT_RIGHT,
		SL_BYTEORDER_LITTLEENDIAN
	};
	SLDataSource audioSource = {
		&bufferQueueLocator, &pcmFormat
	};

	SLDataLocator_OutputMix outputMixLocator = {
		SL_DATALOCATOR_OUTPUTMIX, g_platformOutputMixObject
	};
	SLDataSink audioSink = {
		&outputMixLocator, NULL
	};

	const SLInterfaceID interfaces[] = {
		SL_IID_VOLUME, SL_IID_BUFFERQUEUE
	};
	const SLboolean required[] = {
		SL_BOOLEAN_TRUE, SL_BOOLEAN_TRUE
	};
	(*g_platformEngine)->CreateAudioPlayer(
		g_platformEngine,
		&g_platformPlayerObject,
		&audioSource,
		&audioSink,
		2,
		interfaces,
		required);
	(*g_platformPlayerObject)->Realize(
		g_platformPlayerObject, SL_BOOLEAN_FALSE);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject, SL_IID_PLAY, &g_platformPlay);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject,
		SL_IID_BUFFERQUEUE,
		&g_platformBufferQueue);
	(*g_platformBufferQueue)->RegisterCallback(
		g_platformBufferQueue, platformBufferQueueCallback, engine);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject, SL_IID_VOLUME, &g_platformVolume);

	engine->m_sampleRate = 44100;
	engine->m_outputInterface = NULL;
	for (u32 i = 0; i < 4; ++i) {
		memset(
			g_platformBuffers[i],
			0,
			PLATFORM_BUFFER_BYTES);
	}
	for (u32 i = 0; i < 3; ++i) {
		engine->renderAudio(
			g_platformBuffers[i], engine->m_mixBufferSamples);
	}
	g_platformBufferIndex = 3;

	engine->prepareOutputBuffer();
	(*g_platformBufferQueue)->Enqueue(
		g_platformBufferQueue,
		g_platformBuffers[0],
		engine->m_mixBufferSamples);
	engine->prepareOutputBuffer();
	(*g_platformBufferQueue)->Enqueue(
		g_platformBufferQueue,
		g_platformBuffers[1],
		engine->m_mixBufferSamples);
	(*g_platformPlay)->SetPlayState(
		g_platformPlay, SL_PLAYSTATE_PLAYING);
	return true;
}

//! プラットフォーム側の待機。ミリ秒で指定された時間だけスレッドを止める。
void sleepOpenSLPlatform(KLBOpenSLNewEngine*, u32 msec) {
	usleep(msec * 1000);
}

s32 KLBOpenSLNewEngine::workerThread(void*, void* data) {
	KLBOpenSLNewEngine* engine =
		static_cast<KLBOpenSLNewEngine*>(data);
	engine->m_workerEnabled = true;
	while (engine->m_workerEnabled) {
		engine->processAudio();
		usleep(15000);
	}
	engine->m_workerStopped = true;
	return 0;
}

void pauseOpenSLActivity(KLBOpenSLNewEngine*) {
	(*g_platformPlay)->SetPlayState(g_platformPlay, SL_PLAYSTATE_PAUSED);
}

extern s64  s_lastAudioNanoTime;
extern bool s_resetAudioNanoTime;

//! The worker clock never runs backwards across a suspend.
static inline s64 audioNanoTime() {
	s64 now = CPFInterface::getInstance().platform().nanotime();
	if (now >= s_lastAudioNanoTime
	 || ((s_lastAudioNanoTime ^ now) < 0)
	 || s_resetAudioNanoTime) {
		s_resetAudioNanoTime = false;
		s_lastAudioNanoTime  = now;
	}
	return s_lastAudioNanoTime & 0x7fffffffffffffffLL;
}

//! Activity resume restarts the platform player and rebases the worker
//! clock, so the first frame after resume does not see the paused span.
void resumeOpenSLActivity(KLBOpenSLNewEngine* engine) {
	engine->m_lastWorkerTime = audioNanoTime();
	(*g_platformPlay)->SetPlayState(g_platformPlay, SL_PLAYSTATE_PLAYING);
}

void shutdownOpenSLPlatform(KLBOpenSLNewEngine*) {
	g_platformAudioEngine = NULL;

	if (g_platformPlay) {
		(*g_platformPlay)->SetPlayState(g_platformPlay, SL_PLAYSTATE_STOPPED);
		g_platformPlay = NULL;
	}
	if (g_platformBufferQueue) {
		(*g_platformBufferQueue)->Clear(g_platformBufferQueue);
		g_platformBufferQueue = NULL;
	}
	g_platformVolume = NULL;

	(*g_platformPlayerObject)->Destroy(g_platformPlayerObject);
	g_platformPlayerObject = NULL;

	if (g_platformOutputMixObject) {
		(*g_platformOutputMixObject)->Destroy(g_platformOutputMixObject);
	}
	if (g_platformEngineObject) {
		(*g_platformEngineObject)->Destroy(g_platformEngineObject);
		g_platformEngineObject = NULL;
		g_platformEngine = NULL;
	}
}

void KLBOpenSLNewEngine::onHeadsetActive() {
	if (g_platformPlay) {
		(*g_platformPlay)->SetPlayState(
			g_platformPlay, SL_PLAYSTATE_STOPPED);
		g_platformPlay = NULL;
	}
	if (g_platformBufferQueue) {
		(*g_platformBufferQueue)->Clear(g_platformBufferQueue);
		g_platformBufferQueue = NULL;
	}
	g_platformVolume = NULL;

	(*g_platformPlayerObject)->Destroy(g_platformPlayerObject);
	g_platformPlayerObject = NULL;

	SLDataLocator_AndroidSimpleBufferQueue bufferQueueLocator = {
		SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE, 2
	};
	SLDataFormat_PCM pcmFormat = {
		SL_DATAFORMAT_PCM,
		2,
		SL_SAMPLINGRATE_44_1,
		SL_PCMSAMPLEFORMAT_FIXED_16,
		SL_PCMSAMPLEFORMAT_FIXED_16,
		SL_SPEAKER_FRONT_LEFT | SL_SPEAKER_FRONT_RIGHT,
		SL_BYTEORDER_LITTLEENDIAN
	};
	SLDataSource audioSource = {
		&bufferQueueLocator, &pcmFormat
	};
	SLDataLocator_OutputMix outputMixLocator = {
		SL_DATALOCATOR_OUTPUTMIX, g_platformOutputMixObject
	};
	SLDataSink audioSink = {
		&outputMixLocator, NULL
	};

	const SLInterfaceID interfaces[] = {
		SL_IID_VOLUME, SL_IID_BUFFERQUEUE
	};
	const SLboolean required[] = {
		SL_BOOLEAN_TRUE, SL_BOOLEAN_TRUE
	};
	(*g_platformEngine)->CreateAudioPlayer(
		g_platformEngine,
		&g_platformPlayerObject,
		&audioSource,
		&audioSink,
		2,
		interfaces,
		required);
	(*g_platformPlayerObject)->Realize(
		g_platformPlayerObject, SL_BOOLEAN_FALSE);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject, SL_IID_PLAY, &g_platformPlay);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject,
		SL_IID_BUFFERQUEUE,
		&g_platformBufferQueue);
	(*g_platformBufferQueue)->RegisterCallback(
		g_platformBufferQueue, platformBufferQueueCallback, this);
	(*g_platformPlayerObject)->GetInterface(
		g_platformPlayerObject, SL_IID_VOLUME, &g_platformVolume);

	m_sampleRate = 44100;
	m_outputInterface = NULL;
	for (u32 i = 0; i < 4; ++i) {
		memset(g_platformBuffers[i], 0, PLATFORM_BUFFER_BYTES);
	}
	for (u32 i = 0; i < 3; ++i) {
		renderAudio(g_platformBuffers[i], m_mixBufferSamples);
	}
	g_platformBufferIndex = 3;

	prepareOutputBuffer();
	(*g_platformBufferQueue)->Enqueue(
		g_platformBufferQueue,
		g_platformBuffers[0],
		m_mixBufferSamples);
	prepareOutputBuffer();
	(*g_platformBufferQueue)->Enqueue(
		g_platformBufferQueue,
		g_platformBuffers[1],
		m_mixBufferSamples);
	(*g_platformPlay)->SetPlayState(
		g_platformPlay, SL_PLAYSTATE_PLAYING);
}

void prepareOpenSLPlayback(bool) {
}

bool isOpenSLPlaybackBlocked() {
	return false;
}
