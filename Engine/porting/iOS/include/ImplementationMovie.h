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
#ifndef ImplementationMovie_h
#define ImplementationMovie_h

#import <CoreVideo/CoreVideo.h>
#include "CKLBTextureMovie.h"

@class MovieManager;

class ImplementationMovie : public IMovieInterface
{
public:
	ImplementationMovie();
	virtual ~ImplementationMovie();

	bool init(const char* url, s32 width, s32 height);

	virtual u32  getTextureTarget();
	virtual bool isInfoReady();
	virtual bool isFrameReady();
	virtual void refreshTexture(u32* textureName);
	virtual u32  getTextureName();
	virtual void getUV(float* uv);
	virtual void getSize(s32* size);
	virtual void update();
	virtual void setPlay();
	virtual void setPause();
	virtual void resetLoop();

private:
	u32							m_textureName;
	s32							m_width;
	s32							m_height;
	float						m_uv[4];
	bool						m_infoReady;
	bool						m_frameReady;
	CVOpenGLESTextureCacheRef	m_textureCache;
	CVOpenGLESTextureRef		m_texture;
	CVPixelBufferRef			m_pixelBuffer;
	MovieManager*				m_movieManager;
};

#endif // ImplementationMovie_h
