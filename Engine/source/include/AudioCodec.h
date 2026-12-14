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

#ifndef AudioCodec_h
#define AudioCodec_h

#include "BaseType.h"
#include "encryptFile.h"

#include <stdio.h>

struct OggVorbis_File;

/**
 * File/decryption state shared by a sound asset and its streaming decoder.
 */
class AudioCodecSource {
public:
	AudioCodecSource();

	CDecryptBaseClass	decryptor;
	FILE*	sourceFile;
	s64		sourceSize;
	s16*		pcmSamples;
	u32		pcmByteCount;
	u32		sampleRate;
	u32		pcmSampleCount;
	s32		durationMs;
	s8		channelCount : 8;
	bool		interleavedStereo;
	u32		decodeSampleOffset;
	u32		pcmReadPosition;
	u32		playbackSampleRate;
};

class IAudioCodecInstance {
public:
	virtual ~IAudioCodecInstance();

	virtual bool initInstance(AudioCodecSource* source, s32 bufferingMode) = 0;
	virtual void shutDownInstance(AudioCodecSource* source) = 0;
	virtual bool readSamples(s32 sampleCount, s64 sampleOffset, s16* output) = 0;
};

class IAudioCodec {
public:
	static u32 getPlatformCodecCount();
	static IAudioCodec* getPlatformCodec(u32 index);

	virtual ~IAudioCodec();

	virtual bool init() = 0;
	virtual void shutDown() = 0;
	virtual IAudioCodecInstance* getInstance() const = 0;
	virtual const char* getExtension() const = 0;
};

class OGGVorbisCodecInstance : IAudioCodecInstance {
public:
	OGGVorbisCodecInstance();
	virtual ~OGGVorbisCodecInstance();

	virtual bool initInstance(AudioCodecSource* source, s32 bufferingMode);
	virtual void shutDownInstance(AudioCodecSource* source);
	virtual bool readSamples(s32 sampleCount, s64 sampleOffset, s16* output);

private:
	static size_t read_func(void* buffer, size_t size, size_t count,
						   void* dataSource);
	static int seek_func(void* dataSource, s64 offset, int origin);
	static int close_func(void* dataSource);
	static long tell_func(void* dataSource);

	OggVorbis_File*	m_file;
	size_t			m_position;
	AudioCodecSource*	m_source;
};

class OGGVorbisCodec : IAudioCodec {
public:
	virtual ~OGGVorbisCodec();

	virtual bool init();
	virtual void shutDown();
	virtual IAudioCodecInstance* getInstance() const;
	virtual const char* getExtension() const;
};

#if defined(__APPLE__)
#include <AudioToolbox/AudioToolbox.h>

/**
 * MP3 through Extended Audio File Services: the whole (decrypted) file is
 * kept in memory and read by the AudioFile callbacks.
 */
class MP3IOSCodecInstance : IAudioCodecInstance {
public:
	MP3IOSCodecInstance();
	virtual ~MP3IOSCodecInstance();

	virtual bool initInstance(AudioCodecSource* source, s32 bufferingMode);
	virtual void shutDownInstance(AudioCodecSource* source);
	virtual bool readSamples(s32 sampleCount, s64 sampleOffset, s16* output);

private:
	void release() {
		if (m_source->sourceFile) {
			fclose(m_source->sourceFile);
			m_source->sourceFile = NULL;
		}
		if (m_data) {
			delete[] m_data;
			m_data = NULL;
		}
		if (m_audioFileOpened) {
			AudioFileClose(m_audioFile);
			m_audioFileOpened = false;
		}
		if (m_extAudioFileOpened) {
			ExtAudioFileDispose(m_extAudioFile);
			m_extAudioFileOpened = false;
		}
	}

	static OSStatus readProc(void* clientData, SInt64 position, UInt32 requestCount,
							 void* buffer, UInt32* actualCount);
	static SInt64 getSizeProc(void* clientData);

	AudioCodecSource*			m_source;
	AudioFileID					m_audioFile;
	ExtAudioFileRef				m_extAudioFile;
	volatile s32				m_decodeCountdown;
	bool						m_audioFileOpened;
	bool						m_extAudioFileOpened;
	u8*							m_data;
	u32							m_dataSize;
	AudioStreamBasicDescription	m_fileFormat;
	AudioStreamBasicDescription	m_clientFormat;
};

class MP3IOSCodec : IAudioCodec {
public:
	virtual ~MP3IOSCodec();

	virtual bool init();
	virtual void shutDown();
	virtual IAudioCodecInstance* getInstance() const;
	virtual const char* getExtension() const;
};
#endif

#endif
