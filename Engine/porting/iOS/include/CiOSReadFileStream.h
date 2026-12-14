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
//  CiOSReadFileStream.h
//
//

#ifndef CiOSReadFileStream_h
#define CiOSReadFileStream_h

#include "BaseType.h"
#include "FileSystem.h"
#include "encryptFile.h"

// ファイルアクセスクラス実装
class CiOSReadFileStream : public IReadStream
{
private:
    typedef struct {
        const char * top;
        int          loc;       // 0 で　install, 1 で external
        bool         readonly;  // true の場合、その領域には書き込めない
    } LOCLIST;
    static const LOCLIST m_toplevel[];
    
    // ファクトリとなるクラスメソッド以外で勝手に new はできない
    CiOSReadFileStream(u32 allowedFormats = 0);
    
	inline void decrypt(void* ptr, u32 length) {
        m_decrypter.decryptBlck(ptr, length);
    }
public:
    // delete はできる。
    virtual ~CiOSReadFileStream();
	bool setUserOnly();
	inline void decryptSetup(const u8* ptr) {
		u8 header[4] = { 0, 0, 0, 0 };
		u8 extendedHeader[128];

		if (m_fp) {
			fread(header, 1, 4, m_fp);
		}

		u32 headerSize = 0;
		m_decrypter.decryptSetup(ptr, header, &headerSize);
		if (m_fp) {
			if (headerSize > 4) {
				const u32 extendedHeaderSize = headerSize - 4;
				fread(extendedHeader, 1, extendedHeaderSize, m_fp);
				m_decrypter.finishSetup(extendedHeader,
					reinterpret_cast<const char*>(ptr));
			}
			fseek(m_fp, headerSize, SEEK_SET);
		}
	}
    
    // 指定されたパスで CiOSReadStream インスタンスを作り、そのポインタを返す。
    static CiOSReadFileStream * openStream(const char * path, const char * home, u32 allowedFormats = 0);
    
    // 指定されたパス名称を EXTERN -> INSTALL の順に検索し、先に見つかった方でCiOSReadStreamインスタンスを作る。
    static CiOSReadFileStream * openAssets(const char * path, const char * home, u32 allowedFormats = 0);
    
    s32     getSize();
    s32     getPosition();
    u8      readU8();
    u16     readU16();
    u32     readU32();
    float   readFloat();
    bool    readBlock(void * buffer, u32 byteSize);
    ESTATUS getStatus();
    
    size_t  readU16arr(u16 * pBufferU16, size_t items);
    size_t  readU32arr(u32 * PBufferU32, size_t items);
    
    IWriteStream * getWriteStream();

private:
    CDecryptBaseClass   m_decrypter;
    
    const char* m_fullpath; //!< オープン後は基本不要だが、ファイルの物理的フルパス文字列
    ESTATUS     m_eStat;
    FILE      * m_fp;
    int         m_fd;
    bool        m_bReadOnly;    // true のときは read only なので、WriteStreamを返さない。
    
#ifdef DEBUG_MEMORY
    CiOSReadFileStream  *   m_pPrev;
    CiOSReadFileStream  *   m_pNext;
    
    static CiOSReadFileStream * ms_pBegin;
    static CiOSReadFileStream * ms_pEnd;
#endif
};


#endif
