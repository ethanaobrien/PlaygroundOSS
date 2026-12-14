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

#include "AudioCodec.h"
#include "CPFInterface.h"
#include "assert_klb.h"
#include "ivorbisfile.h"

#include <stdlib.h>
#include <string.h>

bool
OGGVorbisCodec::init() {
	return true;
}

void
OGGVorbisCodec::shutDown() {
}

OGGVorbisCodec::~OGGVorbisCodec() {
}

const char*
OGGVorbisCodec::getExtension() const {
	return ".ogg";
}

IAudioCodecInstance*
OGGVorbisCodec::getInstance() const {
	return (IAudioCodecInstance*)KLBNEW(OGGVorbisCodecInstance);
}

OGGVorbisCodecInstance::OGGVorbisCodecInstance()
: m_file(NULL)
, m_position(0) {
}

size_t
OGGVorbisCodecInstance::read_func(void* buffer, size_t size, size_t count,
									 void* dataSource) {
	OGGVorbisCodecInstance* instance =
		static_cast<OGGVorbisCodecInstance*>(dataSource);
	const u32 byteCount = static_cast<u32>(size * count);
	const size_t bytesRead = fread(buffer, 1, byteCount,
								 instance->m_source->sourceFile);
	if (CPFInterface::getInstance().platform().useEncryption()) {
		instance->m_source->decryptor.decryptBlck(buffer, static_cast<u32>(bytesRead));
	}
	instance->m_position += bytesRead;
	return bytesRead;
}

int
OGGVorbisCodecInstance::seek_func(void* dataSource, s64 offset, int origin) {
	OGGVorbisCodecInstance* instance =
		static_cast<OGGVorbisCodecInstance*>(dataSource);
	s64 position = instance->m_position;
	if (origin == SEEK_SET) {
		position = static_cast<u32>(offset);
	} else if (origin == SEEK_CUR) {
		position += static_cast<u32>(offset);
	} else if (origin == SEEK_END) {
		position = instance->m_source->sourceSize;
	}
	instance->m_position = position;
	fseek(instance->m_source->sourceFile,
		  instance->m_position + instance->m_source->decryptor.getHeaderSize(), SEEK_SET);
	instance->m_source->decryptor.gotoOffset(static_cast<u32>(instance->m_position));
	return 0;
}

int
OGGVorbisCodecInstance::close_func(void* dataSource) {
	OGGVorbisCodecInstance* instance =
		static_cast<OGGVorbisCodecInstance*>(dataSource);
	if (instance->m_source->sourceFile) {
		fclose(instance->m_source->sourceFile);
		instance->m_source->sourceFile = NULL;
	}
	return 0;
}

long
OGGVorbisCodecInstance::tell_func(void* dataSource) {
	OGGVorbisCodecInstance* instance =
		static_cast<OGGVorbisCodecInstance*>(dataSource);
	return static_cast<long>(instance->m_position);
}

bool
OGGVorbisCodecInstance::initInstance(AudioCodecSource* source, s32 bufferingMode) {
	m_file = static_cast<OggVorbis_File*>(calloc(1, sizeof(OggVorbis_File)));
	if (!m_file) {
		return false;
	}

	m_source = source;
	ov_callbacks callbacks;
	callbacks.read_func  = read_func;
	callbacks.seek_func  = seek_func;
	callbacks.close_func = close_func;
	callbacks.tell_func  = tell_func;
	klb_assertNull(ov_open_callbacks(this, m_file, NULL, 0, callbacks) == 0, "");

	vorbis_info* info = ov_info(m_file, -1);
	const ogg_int64_t frames = ov_pcm_total(m_file, -1);
	klb_assertNull(frames > 0, "");

	const u32 durationMs = static_cast<u32>((frames * 1000) / info->rate);
	AudioCodecSource* output = m_source;
	output->durationMs = durationMs;
	output->channelCount = static_cast<s8>(info->channels);
	const u32 totalSamples = static_cast<u32>(frames)
								 * static_cast<s32>(output->channelCount);
	output->pcmByteCount = totalSamples;
	output->pcmSampleCount = bufferingMode == 2 ? 0 : totalSamples;
	AudioCodecSource* finalOutput = m_source;
	finalOutput->interleavedStereo = finalOutput->channelCount == 2;
	finalOutput->sampleRate = static_cast<u32>(info->rate);
	return true;
}

void
OGGVorbisCodecInstance::shutDownInstance(AudioCodecSource*) {
	if (m_file) {
		ov_clear(m_file);
		free(m_file);
		m_file = NULL;
	}
}

OGGVorbisCodecInstance::~OGGVorbisCodecInstance() {
}

bool
OGGVorbisCodecInstance::readSamples(s32 sampleCount, s64 sampleOffset, s16* output) {
	int bitstream = 0;
	u32 remainingBytes = sampleCount * static_cast<s32>(sizeof(s16));
	if (ov_pcm_seek(m_file, sampleOffset) == 0) {
		char* cursor = reinterpret_cast<char*>(output);
		long bytesRead;
		do {
			bytesRead = ov_read(m_file, cursor,
							remainingBytes > 4096 ? 4096 : remainingBytes,
							&bitstream);
			cursor += bytesRead & ~1L;
			remainingBytes -= bytesRead;
		} while (bytesRead > 0 && remainingBytes != 0);

		if (remainingBytes != 0) {
			memset(cursor, 0, remainingBytes);
		}
		return true;
	}
	memset(output, 0, remainingBytes);
	return false;
}


#if defined(__APPLE__)
bool
MP3IOSCodec::init() {
	return true;
}

void
MP3IOSCodec::shutDown() {
}

MP3IOSCodec::~MP3IOSCodec() {
}

const char*
MP3IOSCodec::getExtension() const {
	return ".mp3";
}

IAudioCodecInstance*
MP3IOSCodec::getInstance() const {
	return (IAudioCodecInstance*)KLBNEW(MP3IOSCodecInstance);
}

MP3IOSCodecInstance::MP3IOSCodecInstance()
: m_audioFileOpened(false)
, m_extAudioFileOpened(false)
, m_data(NULL) {
}

MP3IOSCodecInstance::~MP3IOSCodecInstance() {
	release();
}

OSStatus
MP3IOSCodecInstance::readProc(void* clientData, SInt64 position, UInt32 requestCount,
							  void* buffer, UInt32* actualCount) {
	MP3IOSCodecInstance* instance =
		static_cast<MP3IOSCodecInstance*>(clientData);
	UInt32 count;
	OSStatus result;
	if (static_cast<u64>(position) <= instance->m_dataSize) {
		const UInt32 available = instance->m_dataSize - position;
		count = available < requestCount ? available : requestCount;
		if (count > 0) {
			memcpy(buffer, instance->m_data + position, count);
			result = noErr;
		} else {
			result = kAudioFileEndOfFileError;
		}
	} else {
		count = 0;
		result = kAudioFilePositionError;
	}
	*actualCount = count;
	return result;
}

SInt64
MP3IOSCodecInstance::getSizeProc(void* clientData) {
	MP3IOSCodecInstance* instance =
		static_cast<MP3IOSCodecInstance*>(clientData);
	return instance->m_dataSize;
}

bool
MP3IOSCodecInstance::initInstance(AudioCodecSource* source, s32 bufferingMode) {
	SInt64 fileFrames;
	UInt32 framesSize;
	UInt32 propertySize;

	m_source = source;
	s32 current = ftell(m_source->sourceFile);
	fseek(m_source->sourceFile, 0, SEEK_END);
	s32 end = ftell(m_source->sourceFile);
	fseek(m_source->sourceFile, current, SEEK_SET);
	s32 size = end - current;
	m_data = new u8[size];
	switch (bufferingMode) {
	case 0:
		m_decodeCountdown = 1;
		break;
	case 1:
		m_decodeCountdown = 2;
		break;
	case 2:
		m_decodeCountdown = -1;
		break;
	}
	const size_t bytesRead = fread(m_data, 1, size, m_source->sourceFile);
	fclose(m_source->sourceFile);
	m_source->sourceFile = NULL;
	if (CPFInterface::getInstance().platform().useEncryption()) {
		m_source->decryptor.decryptBlck(m_data, static_cast<u32>(bytesRead));
	}
	m_dataSize = static_cast<u32>(bytesRead);

	if (AudioFileOpenWithCallbacks(this, readProc, NULL, getSizeProc, NULL, 0,
								   &m_audioFile) == noErr) {
		m_audioFileOpened = true;
		if (ExtAudioFileWrapAudioFileID(m_audioFile, false, &m_extAudioFile) == noErr) {
			m_extAudioFileOpened = true;

			propertySize = sizeof(m_fileFormat);
			memset(&m_fileFormat, 0, sizeof(m_fileFormat));
			if (ExtAudioFileGetProperty(m_extAudioFile, kExtAudioFileProperty_FileDataFormat,
										&propertySize, &m_fileFormat) == noErr) {
				m_clientFormat.mSampleRate = m_fileFormat.mSampleRate;
				m_clientFormat.mFormatID = kAudioFormatLinearPCM;
				m_clientFormat.mFormatFlags = kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked;
				m_clientFormat.mChannelsPerFrame = m_fileFormat.mChannelsPerFrame;
				m_clientFormat.mBitsPerChannel = 16;
				m_clientFormat.mBytesPerPacket = m_clientFormat.mChannelsPerFrame * m_clientFormat.mBitsPerChannel / 8;
				m_clientFormat.mBytesPerFrame = m_clientFormat.mBytesPerPacket;
				m_clientFormat.mFramesPerPacket = 1;
				if (ExtAudioFileSetProperty(m_extAudioFile, kExtAudioFileProperty_ClientDataFormat,
											sizeof(m_clientFormat), &m_clientFormat) == noErr) {
					fileFrames = -1;
					framesSize = sizeof(fileFrames);
					const u64 frames = ExtAudioFileGetProperty(m_extAudioFile,
						kExtAudioFileProperty_FileLengthFrames, &framesSize, &fileFrames) == noErr
						? fileFrames : 0;

					const Float64 sampleRate = m_fileFormat.mSampleRate;
					const s8 channels = static_cast<s8>(m_fileFormat.mChannelsPerFrame);
					const u64 scaledFrames = frames * 1000;
					const u32 totalSamples = static_cast<u32>(frames) * channels;
					AudioCodecSource* output = m_source;
					output->channelCount = channels;
					output->durationMs = static_cast<u32>(scaledFrames / static_cast<u32>(sampleRate));
					output->pcmByteCount = totalSamples;
					output->pcmSampleCount = bufferingMode == 2 ? 0 : totalSamples;
					output->interleavedStereo = output->channelCount == 2;
					output->sampleRate = static_cast<u32>(sampleRate);
				}
				return true;
			}
		}
	}
	release();
	return false;
}

void
MP3IOSCodecInstance::shutDownInstance(AudioCodecSource*) {
	release();
}

bool
MP3IOSCodecInstance::readSamples(s32 sampleCount, s64 sampleOffset, s16* output) {
	if (ExtAudioFileSeek(m_extAudioFile, sampleOffset) == noErr) {
		UInt32 frames = sampleCount;
		AudioBufferList bufferList;
		bufferList.mNumberBuffers = 1;
		bufferList.mBuffers[0].mNumberChannels = m_source->channelCount;
		bufferList.mBuffers[0].mData = output;
		bufferList.mBuffers[0].mDataByteSize = sampleCount * sizeof(s16);
		if (ExtAudioFileRead(m_extAudioFile, &frames, &bufferList) == noErr) {
			if (m_decodeCountdown > 0) {
				--m_decodeCountdown;
			}
			if (m_decodeCountdown == 0) {
				release();
			}
			return true;
		}
	}
	return false;
}
#endif

IAudioCodec*
IAudioCodec::getPlatformCodec(u32 index) {
	if (index == 0) {
		return (IAudioCodec*)KLBNEW(OGGVorbisCodec);
	}
#if defined(__APPLE__)
	if (index == 1) {
		return (IAudioCodec*)KLBNEW(MP3IOSCodec);
	}
#endif
	return NULL;
}

u32
IAudioCodec::getPlatformCodecCount() {
#if defined(__APPLE__)
	return 2;
#else
	return 1;
#endif
}
