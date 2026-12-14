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
//  CiOSPlatform.cpp
//
//
#include <iostream>
#include <sstream>
#include <string>
#include <map>
#include <pthread.h>
#include <time.h>
#include <sys/param.h>
#include <sys/mount.h>
#import <mach/mach.h>
#import <mach/mach_time.h>
#import <CommonCrypto/CommonDigest.h>
#import <CommonCrypto/CommonCryptor.h>
#import <Security/Security.h>
#import <StoreKit/StoreKit.h>
#import <SafariServices/SafariServices.h>
#import <WebKit/WebKit.h>
#import <AppTrackingTransparency/AppTrackingTransparency.h>
#import <sys/xattr.h>
#import <sys/types.h>
#import <sys/stat.h>
#import <sys/sysctl.h>

#include "RenderingFramework.h"
#include "CiOSPlatform.h"
#include "CiOSIFFont.h"
#include "CiOSReadFileStream.h"
#include "CSockReadStream.h"
#include "CAndroidPathConv.h"
#include "CiOSWriteFileStream.h"
#include "CiOSWidget.h"
#include "CiOSSysResource.h"
#include "CiOSTmpFile.h"
#include "CKLBLuaEnv.h"
#include "CKLBJsonItem.h"
#include "CKLBUtility.h"
#include "CKLBScriptEnv.h"
#include "CKLBMotionManager.h"
#include "ImplementationMovie.h"
#import "KLBPlaygroundExtension.h"
#import "BacktraceExtension.h"
#import "SDKWrapper.h"
#include "FontRendering.h"
#include "HttpObject.h"

// 端末の整合性情報で使う文字列 (難読化済み)
#define INTEGRITY_UNIT_DATABASE_ASSET_PATH "h\177\200g}>H=aj4\177ge{%l~zn?tu}\0"
#define INTEGRITY_UNIT_DATABASE_HASH_KEY "ebdqme6\0"

#define DECODE_DEVICE_INTEGRITY_STRING(rounds, destination, encoded)		\
	do {																\
		const char* decodeSource = encoded;								\
		const int decodeLength = strlen(decodeSource) + 1;				\
		for (unsigned int decodeRound = 0;								\
			 decodeRound < rounds; ++decodeRound)						\
		{																\
			for (int decodeIndex = 0;									\
				 decodeIndex != decodeLength; ++decodeIndex) {			\
				destination[decodeIndex] =								\
					((decodeSource[decodeIndex] - 1) ^					\
					 (decodeIndex + 1)) - 1;								\
			}															\
			decodeSource = destination;									\
		}																\
		*(destination + decodeLength - 1) = '\0';						\
	} while (0)

typedef std::map<std::string, std::string> DevicePropertyMap;

CiOSPlatform * CiOSPlatform::m_instance = 0;

CiOSIFFont s_fontSystem;

static mach_port_t s_hostPort = mach_host_self();
static vm_statistics_data_t s_vmStatistics;
static mach_msg_type_number_t s_vmStatisticsCount = HOST_VM_INFO_COUNT;

// 署名検証・暗号化に使う公開鍵の証明書 (DER)
static unsigned char s_publicKey[751] = {
	0x30, 0x82, 0x02, 0xeb, 0x30, 0x82, 0x02, 0x54, 0xa0, 0x03, 0x02, 0x01, 0x02, 0x02, 0x09, 0x00,
	0xc6, 0x66, 0xf9, 0x67, 0x22, 0x68, 0x01, 0x7d, 0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86,
	0xf7, 0x0d, 0x01, 0x01, 0x05, 0x05, 0x00, 0x30, 0x58, 0x31, 0x0b, 0x30, 0x09, 0x06, 0x03, 0x55,
	0x04, 0x06, 0x13, 0x02, 0x4a, 0x50, 0x31, 0x0e, 0x30, 0x0c, 0x06, 0x03, 0x55, 0x04, 0x08, 0x13,
	0x05, 0x54, 0x4f, 0x4b, 0x59, 0x4f, 0x31, 0x12, 0x30, 0x10, 0x06, 0x03, 0x55, 0x04, 0x0a, 0x13,
	0x09, 0x4b, 0x4c, 0x61, 0x62, 0x47, 0x61, 0x6d, 0x65, 0x73, 0x31, 0x25, 0x30, 0x23, 0x06, 0x09,
	0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x09, 0x01, 0x16, 0x16, 0x69, 0x6e, 0x66, 0x6f, 0x2d,
	0x6c, 0x6f, 0x76, 0x65, 0x6c, 0x69, 0x76, 0x65, 0x40, 0x6b, 0x6c, 0x61, 0x62, 0x2e, 0x63, 0x6f,
	0x6d, 0x30, 0x1e, 0x17, 0x0d, 0x31, 0x34, 0x31, 0x32, 0x32, 0x35, 0x30, 0x39, 0x35, 0x39, 0x35,
	0x32, 0x5a, 0x17, 0x0d, 0x32, 0x34, 0x31, 0x32, 0x32, 0x32, 0x30, 0x39, 0x35, 0x39, 0x35, 0x32,
	0x5a, 0x30, 0x58, 0x31, 0x0b, 0x30, 0x09, 0x06, 0x03, 0x55, 0x04, 0x06, 0x13, 0x02, 0x4a, 0x50,
	0x31, 0x0e, 0x30, 0x0c, 0x06, 0x03, 0x55, 0x04, 0x08, 0x13, 0x05, 0x54, 0x4f, 0x4b, 0x59, 0x4f,
	0x31, 0x12, 0x30, 0x10, 0x06, 0x03, 0x55, 0x04, 0x0a, 0x13, 0x09, 0x4b, 0x4c, 0x61, 0x62, 0x47,
	0x61, 0x6d, 0x65, 0x73, 0x31, 0x25, 0x30, 0x23, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d,
	0x01, 0x09, 0x01, 0x16, 0x16, 0x69, 0x6e, 0x66, 0x6f, 0x2d, 0x6c, 0x6f, 0x76, 0x65, 0x6c, 0x69,
	0x76, 0x65, 0x40, 0x6b, 0x6c, 0x61, 0x62, 0x2e, 0x63, 0x6f, 0x6d, 0x30, 0x81, 0x9f, 0x30, 0x0d,
	0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00, 0x03, 0x81, 0x8d,
	0x00, 0x30, 0x81, 0x89, 0x02, 0x81, 0x81, 0x00, 0xc1, 0xa5, 0x43, 0x14, 0x56, 0x31, 0xd6, 0x34,
	0x8e, 0x6a, 0xdd, 0x94, 0x63, 0x17, 0x5b, 0xcf, 0x9e, 0x1f, 0xa6, 0x68, 0x41, 0x9d, 0x6d, 0x99,
	0x1e, 0xa2, 0xc5, 0x6f, 0xcc, 0xbc, 0xad, 0x07, 0x2f, 0x5e, 0x60, 0x9f, 0x6a, 0x2d, 0x8c, 0x85,
	0x5f, 0x13, 0x98, 0xd4, 0xb8, 0xa0, 0x81, 0x6c, 0x8e, 0x2d, 0x2f, 0xb1, 0x11, 0x53, 0x29, 0x57,
	0x70, 0x3a, 0x7e, 0xb2, 0x37, 0x55, 0xec, 0x24, 0x56, 0xe0, 0xb0, 0x9d, 0xae, 0x76, 0xb2, 0xc0,
	0x99, 0x71, 0x04, 0x81, 0x03, 0x4d, 0xd8, 0x91, 0xe6, 0xff, 0x71, 0xf1, 0xe4, 0xe4, 0x28, 0x6c,
	0x0d, 0x43, 0xf5, 0xbe, 0x60, 0x1b, 0x96, 0x83, 0x1b, 0xf5, 0xff, 0xbe, 0x0e, 0x8c, 0x3a, 0x67,
	0x8c, 0xae, 0x6c, 0x55, 0xa6, 0x05, 0x53, 0x02, 0x1c, 0x0e, 0xa5, 0x7e, 0x25, 0x03, 0x3c, 0x78,
	0xc8, 0xf0, 0x9a, 0x86, 0xe7, 0xa5, 0xc9, 0x29, 0x02, 0x03, 0x01, 0x00, 0x01, 0xa3, 0x81, 0xbc,
	0x30, 0x81, 0xb9, 0x30, 0x1d, 0x06, 0x03, 0x55, 0x1d, 0x0e, 0x04, 0x16, 0x04, 0x14, 0xad, 0xf0,
	0x8e, 0xab, 0x13, 0x58, 0x25, 0x4f, 0xb7, 0x40, 0x90, 0x61, 0x29, 0x32, 0x93, 0x69, 0xef, 0xae,
	0xbe, 0x74, 0x30, 0x81, 0x89, 0x06, 0x03, 0x55, 0x1d, 0x23, 0x04, 0x81, 0x81, 0x30, 0x7f, 0x80,
	0x14, 0xad, 0xf0, 0x8e, 0xab, 0x13, 0x58, 0x25, 0x4f, 0xb7, 0x40, 0x90, 0x61, 0x29, 0x32, 0x93,
	0x69, 0xef, 0xae, 0xbe, 0x74, 0xa1, 0x5c, 0xa4, 0x5a, 0x30, 0x58, 0x31, 0x0b, 0x30, 0x09, 0x06,
	0x03, 0x55, 0x04, 0x06, 0x13, 0x02, 0x4a, 0x50, 0x31, 0x0e, 0x30, 0x0c, 0x06, 0x03, 0x55, 0x04,
	0x08, 0x13, 0x05, 0x54, 0x4f, 0x4b, 0x59, 0x4f, 0x31, 0x12, 0x30, 0x10, 0x06, 0x03, 0x55, 0x04,
	0x0a, 0x13, 0x09, 0x4b, 0x4c, 0x61, 0x62, 0x47, 0x61, 0x6d, 0x65, 0x73, 0x31, 0x25, 0x30, 0x23,
	0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x09, 0x01, 0x16, 0x16, 0x69, 0x6e, 0x66,
	0x6f, 0x2d, 0x6c, 0x6f, 0x76, 0x65, 0x6c, 0x69, 0x76, 0x65, 0x40, 0x6b, 0x6c, 0x61, 0x62, 0x2e,
	0x63, 0x6f, 0x6d, 0x82, 0x09, 0x00, 0xc6, 0x66, 0xf9, 0x67, 0x22, 0x68, 0x01, 0x7d, 0x30, 0x0c,
	0x06, 0x03, 0x55, 0x1d, 0x13, 0x04, 0x05, 0x30, 0x03, 0x01, 0x01, 0xff, 0x30, 0x0d, 0x06, 0x09,
	0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x05, 0x05, 0x00, 0x03, 0x81, 0x81, 0x00, 0x28,
	0x76, 0xa0, 0x8f, 0xc1, 0x30, 0x9f, 0xfe, 0x00, 0xbc, 0x7e, 0x7d, 0x62, 0x28, 0x40, 0x36, 0x31,
	0x0b, 0x61, 0xce, 0xa2, 0xc2, 0x63, 0x57, 0x3c, 0xe4, 0xb9, 0x23, 0xb5, 0x68, 0xc9, 0xcd, 0x6c,
	0xa5, 0xb2, 0x8f, 0x8b, 0xf8, 0x53, 0xc6, 0xf7, 0x71, 0x30, 0xcd, 0x87, 0xd4, 0x4c, 0x11, 0x4e,
	0x38, 0x37, 0xc2, 0x33, 0x43, 0xb0, 0xf2, 0xf0, 0x7e, 0x59, 0xce, 0xca, 0x06, 0x29, 0xf3, 0xa0,
	0x99, 0x67, 0x96, 0xb5, 0x0d, 0x4f, 0x9a, 0x73, 0x40, 0xf6, 0x37, 0xfb, 0x48, 0x9a, 0x7d, 0x5f,
	0x2f, 0x7e, 0x8f, 0x99, 0x91, 0x98, 0x42, 0x0f, 0x4b, 0xcf, 0x4e, 0x66, 0x60, 0x2d, 0x61, 0xb9,
	0x90, 0x74, 0x56, 0x3b, 0x87, 0x13, 0xd1, 0x6a, 0x7f, 0x02, 0x71, 0x9b, 0x4f, 0x76, 0x22, 0x98,
	0x90, 0xc5, 0x46, 0x18, 0x67, 0x86, 0x21, 0x35, 0x2d, 0xce, 0xb9, 0xde, 0x06, 0x3c, 0xa8
};


// フォント対応表。抽象化されたaliasと、実際iOSに渡すフォント名の対応をとる。
CiOSFont::FONTLIST CiOSFont::ms_fontlist[] = {
	// alias        iOS-name
	{ "Georgia",    "Georgia" },
	{ 0, 0 }
};

void
CiOSFont::refreshSystemFont()
{
	if (m_fontname) {
		return;
	}
	// システムフォント
	if ([[[UIDevice currentDevice] systemVersion] floatValue] < 8.2) {
		m_tFont = (m_weight > 3) ? [UIFont boldSystemFontOfSize:m_size] : [UIFont systemFontOfSize:m_size];
	} else {
		CGFloat weights[] = {
			UIFontWeightUltraLight,
			UIFontWeightThin,
			UIFontWeightLight,
			UIFontWeightRegular,
			UIFontWeightMedium,
			UIFontWeightSemibold,
			UIFontWeightBold,
			UIFontWeightHeavy,
			UIFontWeightBlack
		};
		m_tFont = [UIFont systemFontOfSize:m_size weight:weights[m_weight]];
	}
	m_tFontScaled = [UIFont systemFontOfSize:m_scaledSize];
}

CiOSFont::CiOSFont(int size, const char * fontName, int weight)
{
	m_size = size * 5.0f / 6.0f;
	m_scaledSize = m_size / CiOSPlatform::getInstance()->m_scale;
	m_weight = weight;

	for(int i = 0; fontName && ms_fontlist[i].alias; i++) {
		if(!strcmp(ms_fontlist[i].alias, fontName)) {
			m_fontname = ms_fontlist[i].fontname;
			NSString * ns_fontname = [NSString stringWithUTF8String:m_fontname];
			m_tFont = [UIFont fontWithName:ns_fontname size:m_size];
			m_tFontScaled = [UIFont fontWithName:ns_fontname size:m_scaledSize];
			return;
		}
	}
	// 該当するものがなければシステムフォント
	m_fontname = 0;
	klb_assertNull(weight >= 0 && weight <= 8, "wrong weight it should be 0~8");
	if ([[[UIDevice currentDevice] systemVersion] floatValue] < 8.2) {
		m_tFont = (m_weight > 3) ? [UIFont boldSystemFontOfSize:m_size] : [UIFont systemFontOfSize:m_size];
	} else {
		CGFloat weights[] = {
			UIFontWeightUltraLight,
			UIFontWeightThin,
			UIFontWeightLight,
			UIFontWeightRegular,
			UIFontWeightMedium,
			UIFontWeightSemibold,
			UIFontWeightBold,
			UIFontWeightHeavy,
			UIFontWeightBlack
		};
		m_tFont = [UIFont systemFontOfSize:m_size weight:weights[m_weight]];
	}
	m_tFontScaled = [UIFont systemFontOfSize:m_scaledSize];
}

	CiOSPlatform *
CiOSPlatform::getInstance()
{
	return m_instance;
}

CiOSFont::~CiOSFont()
{
	m_tFont = 0;
	m_tFontScaled = 0;
	m_fontname = 0;
}


CiOSPlatform::CiOSPlatform(UIViewController<UIAlertViewDelegate,SKProductsRequestDelegate,SKPaymentTransactionObserver,SFSafariViewControllerDelegate> * pViewController, EAGLView * pView, float scale)
: m_pViewController(pViewController), m_pView(pView), m_scale(scale)
{
	m_osVersion = 0;
	m_pSafariViewController = nil;
	m_browserCallback = NULL;
	m_pActivityViewController = nil;
	m_isSafeAreaScreen = false;

    //-----機種取得
    size_t size;
    sysctlbyname("hw.machine", NULL, &size, NULL, 0);
    char* machine = static_cast<char*>(malloc(size));
    sysctlbyname("hw.machine", machine, &size, NULL, 0);
    // ,->_ に整形
    NSString *tmpPlatform = [NSString stringWithCString: machine encoding:NSUTF8StringEncoding];
    NSString *platform = [tmpPlatform stringByReplacingOccurrencesOfString:@"," withString:@"_"];
    free(machine);
    //-----

	NSString * modelname = [[UIDevice currentDevice] model];
	NSArray * aOsVersions = [[[UIDevice currentDevice]systemVersion] componentsSeparatedByString:@"."];
	NSInteger iOsVersionMajor = [[aOsVersions objectAtIndex:0] intValue];
	NSInteger iOsVersionMinor = [[aOsVersions objectAtIndex:1] intValue];
	NSString * tzname = [[NSTimeZone systemTimeZone] abbreviation];
	sprintf(m_platform, "iOS;%s %s %d.%d;%s",
            [platform UTF8String],
			[modelname UTF8String],
			(int)iOsVersionMajor,
			(int)iOsVersionMinor,
			[tzname UTF8String]);

	m_osVersion = [[[UIDevice currentDevice] systemVersion] floatValue];

	// セーフエリア (iPhone X 以降)
	m_safeAreaInset[0] = 0.0f;
	m_safeAreaInset[1] = 0.0f;
	m_safeAreaInset[2] = 0.0f;
	m_safeAreaInset[3] = 0.0f;
	if (@available(iOS 11.0, *)) {
		float bottom = m_pView.safeAreaInsets.bottom;
		if (bottom != 0.0f) {
			m_isSafeAreaScreen = true;
			CGRect frame = [m_pView frame];
			float width  = frame.size.width;
			float height = frame.size.height;
			bool isLandscape = frame.size.width > frame.size.height;
			float longSide  = isLandscape ? width : height;
			float shortSide = isLandscape ? height : width;
			float horizontalInset = (longSide + shortSide * -16.0f / 9.0f) * m_scale * 0.5f;
			horizontalInset = MAX(horizontalInset, 0.0f);
			m_safeAreaInset[0] = horizontalInset;
			m_safeAreaInset[1] = horizontalInset;
			m_safeAreaInset[3] = m_scale * bottom;
		}
	}
	m_instance = this;
}
CiOSPlatform::~CiOSPlatform() {
	m_instance = 0;
}

bool CiOSPlatform::useEncryption() {
	return true;
}

s64
CiOSPlatform::nanotime()
{
	uint64_t tval = mach_absolute_time();
	mach_timebase_info_data_t base;
	mach_timebase_info(&base);

	return (s64)((tval * base.numer) / base.denom);
}

	void
CiOSPlatform::detailedLogging(const char * basefile, const char * functionName, int lineNo, const char * format, ...)
{
}

	void
CiOSPlatform::logging(const char * format, ...)
{
}

void
CiOSPlatform::validateEnvironment()
{
}

const char* CiOSPlatform::getBundleVersion() {
    return [[[NSBundle mainBundle] objectForInfoDictionaryKey: @"CFBundleShortVersionString"] cStringUsingEncoding:NSUTF8StringEncoding];
}

const char* CiOSPlatform::getBundleId() {
    return [[[NSBundle mainBundle] bundleIdentifier] UTF8String];
}

	ITmpFile *
CiOSPlatform::openTmpFile(const char * tmpPath)
{
	@autoreleasepool {
		const char * target = "file://external/";
		int len = strlen(target);
		if(!strncmp(tmpPath, target, len)) {
			// 平成24年11月27日(火)
			// CiOSTmpFileのファイルパスの解決の仕方が'file://'を抜いた状態で解釈するため、
			// CiOSTmpFileへ渡すファイルパスのprefixを'file://'分進めて渡しています。
			tmpPath = tmpPath + 7;
			CiOSTmpFile * pTmpFile = new CiOSTmpFile(tmpPath);
			if(!pTmpFile->isReady()) {
				delete pTmpFile;
				pTmpFile = 0;
			}
			return pTmpFile;
		}
		return 0;
	}
}

bool
CiOSPlatform::removeFileOrFolder(const char* filePath) {
	const char * target = "file://external/";
	int len = strlen(target);
	if(!strncmp(filePath, target, len)) {
		const char * fullpath = CKLBPathConv::getInstance().fullpath(filePath + 7);
		NSFileManager * fileManager = [NSFileManager defaultManager];
		NSString * path = [[[NSString alloc] initWithUTF8String:fullpath] autorelease];
		NSError * error = nil;
		[fileManager removeItemAtPath:path error:&error];
		return error == nil;
	} else {
		return false;
	}
}

#include "FileDelete.h"

const char* getFullNativePath(const char* path) {
	return CKLBPathConv::getInstance().fullpath(path + 7);
}

int
CiOSPlatform::removeTmpFile(const char *tmpPath)
{
	const char * target = "file://external/";
	int len = strlen(target);
	int result = 0;
	if(!strncmp(tmpPath, target, len)) {
		const char * fullpath = CKLBPathConv::getInstance().fullpath(tmpPath + 7);
		result = remove(fullpath);
		if (fullpath) {
			delete [] fullpath;
		}
	}
	return result;
}

void removeTmpFileNative(const char* filePath) {
	remove(filePath);
}

u32
CiOSPlatform::getFreeSpaceExternalKB() {
    struct statfs diskInfo;
    int ret = statfs(CKLBPathConv::getInstance().fullpath("external/"), &diskInfo);
    if (ret != 0) {
        // return 0 for safety in case of fetch error just the same as Android version
        return 0;
    }
    // calculate free space in KB available to non-superusers
    unsigned long long freeKB = (diskInfo.f_bavail * diskInfo.f_bsize) >> 10;
    if (freeKB & ~0xFFFFFF) {
        return 0xFFFFFF;
    }
    return (u32)freeKB;
}

u32
CiOSPlatform::getPhysicalMemKB() {
	//
	// IOS Physical Memory
	//
	size_t length;
	int mib[6];
	int result;

	mib[0] = CTL_HW;
	mib[1] = HW_PHYSMEM;
	length = sizeof(result);
	if (sysctl(mib, 2, &result, &length, NULL, 0) < 0) {
		// If reading fails, return 0
		result = 0;
	} else {
		result >>= 10;
	}
	return (u32)result;
}

bool
CiOSPlatform::isSafeAreaScreen()
{
	return m_isSafeAreaScreen;
}

int
CiOSPlatform::getMaxFrameRate()
{
	return [[UIScreen mainScreen] maximumFramesPerSecond];
}

bool
CiOSPlatform::setFrameRate(int frameRate)
{
	if (frameRate == 120 || frameRate == 60) {
		int maxFrameRate = [[UIScreen mainScreen] maximumFramesPerSecond];
		if (maxFrameRate >= frameRate) {
			double interval = 1.0 / frameRate;
			[m_pView setAnimationInterval:interval];
			return true;
		}
	}
	return false;
}

void
CiOSPlatform::getSafeAreaInset(float* insets)
{
	memcpy(insets, m_safeAreaInset, sizeof(m_safeAreaInset));
}

char*
CiOSPlatform::getDeviceIntegrityInfo(const char* request)
{
	char decodedString[64];
	DevicePropertyMap properties;

	{
		DECODE_DEVICE_INTEGRITY_STRING(3, decodedString,
			INTEGRITY_UNIT_DATABASE_ASSET_PATH);
		char databaseHash[64];
		CKLBUtility::sha1File(decodedString, databaseHash, 40);
		DECODE_DEVICE_INTEGRITY_STRING(1, decodedString,
			INTEGRITY_UNIT_DATABASE_HASH_KEY);
		properties.insert(std::pair<std::string, std::string>(
			decodedString, databaseHash));
	}

	std::stringstream json("");
	json << "{\n";
	for (DevicePropertyMap::const_iterator property = properties.begin();
		 property != properties.end(); ++property)
	{
		json << "\t\"" << property->first.c_str() << "\":\""
			 << property->second.c_str() << "\",\n";
	}
	json << "\t\"" << "Hardware" << "\":\"" << "iOS" << "\"\n";
	json << "}";

	{
		const std::string result = json.str();
		strncpy(m_deviceIntegrityInfo, result.c_str(), 2048);
	}
	return m_deviceIntegrityInfo;
}

void
CiOSPlatform::excludePathFromBackup(const char * fullpath)
{
    NSError *error = nil;
    NSURL *targetUrl = [NSURL fileURLWithPath:[NSString stringWithUTF8String:(fullpath)]];
    [targetUrl setResourceValue: [NSNumber numberWithBool: YES]
                         forKey: NSURLIsExcludedFromBackupKey
                          error: &error];
}

	IReadStream *
CiOSPlatform::openReadStream(const char *pathname, bool decrypt, u32 mode)
{
	// ファイル名の scheme で、どのファイルを開くべきかが決まる。
	if(!strncmp(pathname, "file://", 7)) {
		// ファクトリには scheme を除いたパスが渡される。
		CiOSReadFileStream * pRds = CiOSReadFileStream::openStream(pathname + 7, 0, mode);
		if (decrypt) { pRds->decryptSetup((const u8*)pathname + 7); }
		return pRds;
	}
	// scheme が asset であれば、作るのは CiOSReadFileStream だが、EXTERN -> INSTALL の順で検索する。
	if(!strncmp(pathname, "asset://", 8)) {
		CiOSReadFileStream * pRds = CiOSReadFileStream::openAssets(pathname, 0, mode);
		if (decrypt) { pRds->decryptSetup((const u8*)pathname + 8); }
		return pRds;
	}

	if(!strncmp(pathname, "socket://", 9)) {
		CSockReadStream * pRds = CSockReadStream::openStream(pathname + 9);
		return pRds;
	}
	return 0;
}

IReadStream *
CiOSPlatform::openWriteStream(const char *pathname, bool encrypt, u32 /*mode*/)
{
	// 書き込みストリームは file:// スキームのみを受け付ける。
	if(!strncmp(pathname, "file://", 7)) {
		// ファクトリには scheme を除いたパスが渡される。
		return reinterpret_cast<IReadStream*>(
			CiOSWriteFileStream::openStream(pathname + 7, encrypt));
	}
	return 0;
}

/*!
    @brief  経過時間を取得(sec)
    @param[in]  void
    @return     s64     経過時間(sec)
 */
s64 CiOSPlatform::getElapsedTime(void)
{
    struct timeval boottime;

    int mib[2] = {CTL_KERN, KERN_BOOTTIME};
    size_t size = sizeof(boottime);
    time_t now;
    time_t uptime = 0;
    (void)time(&now);

    if( (sysctl(mib, 2, &boottime, &size, NULL, 0) != -1) && (boottime.tv_sec != 0) )
    {
        uptime = now - boottime.tv_sec;
    }
    return uptime;
}

	void *
CiOSPlatform::getFont(int size, const char * fontName)
{
	CiOSFont * pFont = new CiOSFont(size, fontName, 3);
	return (void *)pFont;
}

	void
CiOSPlatform::deleteFont(void * pFont)
{
	CiOSFont * p_pFont = (CiOSFont *)pFont;
	delete p_pFont;
}

	void
CiOSPlatform::deleteFontSystem(void * pFont)
{
	CiOSFont * p_pFont = (CiOSFont *)pFont;
	if (p_pFont) {
		p_pFont->refreshSystemFont();
	}
}

	void *
CiOSPlatform::getFontSystem()
{
	return &s_fontSystem;
}

void*
CiOSIFFont::getFont(int size, u32 type)
{
	return new CiOSFont(size, NULL, type);
}

void
CiOSIFFont::deleteFont(void* font)
{
	delete static_cast<CiOSFont*>(font);
}

bool
CiOSIFFont::renderText(const char* text, void* font, u32 color,
					   u16 width, u16 height, u8* buffer,
					   s16 stride, s16 baseX, s16 baseY, u32 pixelBytes,
					   float scaleX, float scaleY)
{
	CiOSFont* pFont = static_cast<CiOSFont*>(font);
	if (pFont) {
		STextInfo info;
		info.parseInlineFormatting = true;
		getTextInfo(text, font, &info, scaleX, scaleY);
		int textWidth  = info.width;
		int textHeight = info.height;

		UIFont* uiFont = pFont->getFont();
		float offset = (uiFont.lineHeight - (uiFont.ascender - uiFont.descender)) / 3;

		// グレースケールで文字列を描画する
		u8* pGray = new u8[textWidth * textHeight];
		int top = baseY - (offset + uiFont.ascender);
		bzero(pGray, textWidth * textHeight);
		CGContextRef context = CGBitmapContextCreate(pGray, textWidth, textHeight, 8, textWidth,
													 CGColorSpaceCreateDeviceGray(), kCGImageAlphaNone);
		UIGraphicsPushContext(context);
		NSString* string = [NSString stringWithCString:text encoding:NSUTF8StringEncoding];
		[[UIColor colorWithRed:1.0 green:1.0 blue:1.0 alpha:1.0] set];
		[string drawAtPoint:CGPointMake(0, offset) withFont:uiFont];
		UIGraphicsPopContext();

		// 描画した濃淡をアルファとして色をテクスチャバッファに合成する
		int endY = (top + textHeight > height) ? height - top : textHeight;
		int startY = (top < 0) ? -top : 0;
		int a = color >> 24;
		int r = (color >> 16) & 0xff;
		int g = (color >>  8) & 0xff;
		int b = color & 0xff;
		for (int y = startY; y < endY; y++) {
			u8* pDst = buffer + (y + top) * stride + baseX * 4;
			// CGBitmapContext は上下が逆
			u8* pSrc = pGray + (textHeight - 1 - y) * textWidth;
			for (int x = 0; x < textWidth; x++) {
				int alpha = *pSrc++;
				pDst[0] = pDst[0] + (r - pDst[0]) * alpha / 255;
				pDst[1] = pDst[1] + (g - pDst[1]) * alpha / 255;
				pDst[2] = pDst[2] + (b - pDst[2]) * alpha / 255;
				pDst[3] = pDst[3] + (a - pDst[3]) * alpha / 255;
				pDst += 4;
			}
		}
		delete [] pGray;
		CGContextRelease(context);
	}
	return pFont != 0;
}

bool
CiOSIFFont::getTextInfo(const char* text, void* font, STextInfo* info,
						float scaleX, float scaleY)
{
	CiOSFont* pFont = static_cast<CiOSFont*>(font);
	NSString* string = [NSString stringWithCString:text encoding:NSUTF8StringEncoding];
	if (pFont) {
		UIFont* uiFont = pFont->getFont();
		CGSize size = [string sizeWithAttributes:@{ NSFontAttributeName: uiFont }];
		info->width   = size.width;
		info->height  = size.height;
		info->ascent  = uiFont.ascender;
		info->descent = uiFont.descender;
		info->top     = uiFont.ascender + (uiFont.lineHeight - (uiFont.ascender - uiFont.descender)) / 3;
		info->bottom  = info->top - uiFont.lineHeight;
	}
	return pFont != 0;
}

	void *
CiOSPlatform::getGLExtension(const char * ext)
{
	return 0;
}

char*
CiOSPlatform::createRequestIdHeader()
{
	return 0;
}

const char*
CiOSPlatform::getShaderExtension(int shaderType)
{
	if (shaderType == 0) {
		return "sampler2D";
	}
	return "";
}

const char *
CiOSPlatform::getFullPath(const char *assetPath, bool * isReadOnly)
{
    CKLBPathConv& pathconv = CKLBPathConv::getInstance();

    // ファイル名の scheme で、どのファイルを開くべきかが決まる。
    if(!strncmp(assetPath, "file://", 7)) {
        return pathconv.fullpath(assetPath + 7, 0, isReadOnly);
    }
    // scheme が asset であれば、作るのは CiOSReadFileStream だが、EXTERN -> INSTALL の順で検索する。
    if(!strncmp(assetPath, "asset://", 8)) {
        return pathconv.fullpath(assetPath, 0, isReadOnly);
    }
    return 0;
}

	const char *
CiOSPlatform::getPlatform()
{
	return (const char *)m_platform;
}

const char*
CiOSPlatform::getLangCodeRAW()
{
	NSString* code = [[NSLocale currentLocale] objectForKey:NSLocaleLanguageCode];
	if (code) {
		sprintf(m_languageCode, "%s", [code UTF8String]);
	} else {
		sprintf(m_languageCode, "");
	}
	return m_languageCode;
}

const char*
CiOSPlatform::getCountryCodeRAW()
{
	NSString* code = [[NSLocale currentLocale] objectForKey:NSLocaleCountryCode];
	if (code) {
		sprintf(m_countryCode, "%s", [code UTF8String]);
	} else {
		sprintf(m_countryCode, "");
	}
	return m_countryCode;
}

const char*
CiOSPlatform::getPreferredLangCodeRAW()
{
	NSString* code = [[NSLocale preferredLanguages] objectAtIndex:0];
	if (code) {
		sprintf(m_preferredLanguageCode, "%s", [code UTF8String]);
	} else {
		sprintf(m_preferredLanguageCode, "");
	}
	return m_preferredLanguageCode;
}

//! OSコントロールの生成と破棄
	IWidget *
CiOSPlatform::createControl(IWidget::CONTROL type, int id, const char * caption,
		int x, int y, int width, int height, ...)
{
	IWidget * pRetWidget = 0;
	va_list ap;
	va_start(ap, height);
	switch (type) {
		case IWidget::TEXTBOX:
		case IWidget::PASSWDBOX:
			{
				int maxlen = va_arg(ap, int);
				CiOSTextWidget * pWidget = new CiOSTextWidget(this, maxlen);
				bool result = pWidget->create(type, id, caption, x, y, width, height);
				if(!result) {
					delete pWidget;
					pWidget = 0;
				}
				pRetWidget = pWidget;
				break;
			}
		case IWidget::WEBVIEW:
		case IWidget::WEBNOJUMP:
			{
				// WebView の場合、規定のパラメータ以外にAuthorized Header の token と region のデータがつく。
				const char * token         = va_arg(ap, const char *);
				const char * region        = va_arg(ap, const char *);
				const char * bundleVersion = va_arg(ap, const char *);
				const char * client        = va_arg(ap, const char *);
				const char * consumerKey   = va_arg(ap, const char *);
				const char * applicationId = va_arg(ap, const char *);
				const char * userID        = va_arg(ap, const char *);
				const char * language      = va_arg(ap, const char *);

				CiOSWebWidget * pWidget = new CiOSWebWidget(this);
				bool result = pWidget->create(type, id, caption, x, y, width, height,
						token, region, bundleVersion, client, consumerKey, applicationId, userID, language);
				if(!result) {
					delete pWidget;
					pWidget = 0;
				}
				pRetWidget = pWidget;
				break;
			}
		case IWidget::MOVIEPLAYER:
			{
				CiOSMovieWidget * pWidget = new CiOSMovieWidget(this);
				bool result = pWidget->create(type, id, caption, x, y, width, height);
				if(!result) {
					delete pWidget;
					pWidget = 0;
				}
				pRetWidget = pWidget;
				break;
			}
		case IWidget::BGMOVIEPLAYER:
			{
				CiOSMovieWidget * pWidget = new CiOSMovieWidget(this);
				bool result = pWidget->create(type, id, caption, x, y, width, height);
				if(!result) {
					delete pWidget;
					pWidget = 0;
				}
				pRetWidget = pWidget;
				break;
			}
		case IWidget::ACTIVITYINDICATOR:
			{
				CiOSActivityIndicator * pWidget = new CiOSActivityIndicator(this);
				bool result = pWidget->create(type, id, caption, x, y, width, height);
				if(!result) {
					delete pWidget;
					pWidget = 0;
				}
				pRetWidget = pWidget;
				break;
			}
		default:
			{
				break;
			}
	}
	va_end(ap);
	return pRetWidget;
}

	void
CiOSPlatform::destroyControl(IWidget * pWidget)
{
	delete pWidget;
}

	bool
CiOSPlatform::callApplication(IPlatformRequest::APP_TYPE type, ...)
{
    bool result = true;
    va_list ap;
    va_start(ap, type);

    switch (type) {
        case IPlatformRequest::APP_MAIL:
            {
                //UTF8に変換しないと日本語で化ける 2013-3-5 inada-s
                NSString *addr    = [NSString stringWithCString: va_arg(ap, const char *) encoding:NSUTF8StringEncoding];
                NSString *subject = [NSString stringWithCString: va_arg(ap, const char *) encoding:NSUTF8StringEncoding];
                NSString *body    = [NSString stringWithCString: va_arg(ap, const char *) encoding:NSUTF8StringEncoding];

                NSString *url = [[NSString alloc]initWithFormat:@"mailto:%@?subject=%@&body=%@", addr, subject, body];
                url = [[url stringByAddingPercentEscapesUsingEncoding:NSUTF8StringEncoding]stringByReplacingOccurrencesOfString:@"+" withString:@"%2B"];
                [[UIApplication sharedApplication] openURL:[NSURL URLWithString:url]];
            }
            break;
        case IPlatformRequest::APP_BROWSER:
            {
                NSString *urlString = [NSString stringWithCString: va_arg(ap, const char *) encoding:NSUTF8StringEncoding];
                NSURL *url = [NSURL URLWithString:urlString];
                const char * callback = va_arg(ap, const char *);
                if (callback) {
                    delete [] m_browserCallback;
                    m_browserCallback = CKLBUtility::copyString(callback);
                }
                if (m_osVersion < 9.0f) {
                    [[UIApplication sharedApplication] openURL:url];
                } else {
                    m_pSafariViewController = [[SFSafariViewController alloc] initWithURL:url];
                    [m_pSafariViewController setModalTransitionStyle:UIModalTransitionStyleCrossDissolve];
                    m_pSafariViewController.delegate = m_pViewController;
                    [m_pViewController presentViewController:m_pSafariViewController animated:YES completion:nil];
                    result = false;
                }
            }
            break;
        case IPlatformRequest::APP_UPDATE:
            {
                const char * search_key = va_arg(ap, const char *);
                NSString * url_str = [NSString stringWithFormat:@"http://itunes.apple.com/WebObjects/MZStore.woa/wa/viewSoftwareUpdate?id=%s&mt=8", search_key];
                NSURL *url = [NSURL URLWithString:url_str];
                [[UIApplication sharedApplication] openURL:url];
            }
            break;
        case IPlatformRequest::APP_MAP:
            {
                double latitude  = va_arg(ap, double);
                double longitude = va_arg(ap, double);
                NSURL *url = [NSURL URLWithString:[NSString stringWithFormat:@"https://maps.apple.com/?q=%.15f,%.15f", latitude, longitude]];
                if ([[UIApplication sharedApplication] canOpenURL:url]) {
                    result = [[UIApplication sharedApplication] openURL:url];
                }
            }
            break;
        case IPlatformRequest::APP_SETTINGS:
            {
                [[UIApplication sharedApplication] openURL:[NSURL URLWithString:UIApplicationOpenSettingsURLString]];
            }
            break;
        case IPlatformRequest::APP_COLLABORATION:
            {
                NSURL *url = [NSURL URLWithString:[NSString stringWithUTF8String:va_arg(ap, const char *)]];
                if (![[UIApplication sharedApplication] openURL:url]) {
                    const char * storeUrl = va_arg(ap, const char *);
                    if (!storeUrl) {
                        result = false;
                    } else {
                        url = [NSURL URLWithString:[NSString stringWithUTF8String:storeUrl]];
                        result = [[UIApplication sharedApplication] openURL:url];
                    }
                }
            }
            break;
        case IPlatformRequest::APP_SHARE_CONTENTS:
            {
                const char * callback = va_arg(ap, const char *);
                NSString * text = [NSString stringWithUTF8String:va_arg(ap, const char *)];
                NSString * path = [NSString stringWithUTF8String:va_arg(ap, const char *)];
                UIImage * image = nil;
                if (path) {
                    image = [UIImage imageWithContentsOfFile:path];
                }
                NSArray * items;
                if (image) {
                    items = [NSArray arrayWithObjects:text, image, nil];
                } else {
                    items = [NSArray arrayWithObjects:text, nil];
                }
                m_pActivityViewController = [[[UIActivityViewController alloc] initWithActivityItems:items applicationActivities:nil] autorelease];
                [m_pActivityViewController setCompletionWithItemsHandler:^(NSString *activityType, BOOL completed, NSArray *returnedItems, NSError *activityError) {
                    NSMutableString * activityName = [NSMutableString stringWithUTF8String:"Unknown"];
                    if (activityType) {
                        NSArray * activityNames = @[@"Twitter"];
                        for (NSString * name in activityNames) {
                            if ([activityType containsString:name]) {
                                activityName = [NSMutableString stringWithString:name];
                                break;
                            }
                        }
                    }
                    CKLBScriptEnv::getInstance().call_shareCallback(callback, [activityName UTF8String], completed);
                }];
                [m_pViewController presentViewController:m_pActivityViewController animated:YES completion:nil];
            }
            break;
        case IPlatformRequest::APP_ATT:
            {
                const char * callback = va_arg(ap, const char *);
                bool request = va_arg(ap, int) != 0;
                beforeAssertFunction(callback, request);
            }
            break;
        default:
            result = false;
            break;
    }
    va_end(ap);
    return result;
}

void
CiOSPlatform::clearCookies()
{
	NSHTTPCookieStorage * storage = [NSHTTPCookieStorage sharedHTTPCookieStorage];
	[[storage cookies] enumerateObjectsUsingBlock:^(id cookie, NSUInteger idx, BOOL *stop) {
		[storage deleteCookie:cookie];
	}];

	NSString * libraryPath = [NSSearchPathForDirectoriesInDomains(NSLibraryDirectory, NSUserDomainMask, YES) firstObject];
	NSString * cookiesPath = [libraryPath stringByAppendingPathComponent:@"Cookies"];
	NSString * webKitPath = [libraryPath stringByAppendingPathComponent:@"WebKit"];
	NSFileManager * fileManager = [NSFileManager defaultManager];
	[fileManager removeItemAtPath:cookiesPath error:nil];
	[fileManager removeItemAtPath:webKitPath error:nil];

	if (m_osVersion >= 9.0f) {
		NSSet * dataTypes = [WKWebsiteDataStore allWebsiteDataTypes];
		NSDate * since = [NSDate dateWithTimeIntervalSince1970:0];
		[[WKWebsiteDataStore defaultDataStore] removeDataOfTypes:dataTypes
												   modifiedSince:since
											   completionHandler:^{}];
	}
}

void *
CiOSPlatform::ThreadProc(void * data)
{
	PF_THREAD * pThread = (PF_THREAD *)data;
	if(!(pThread->result = setjmp(pThread->jmp))) {
		pThread->result = (pThread->thread_func)(pThread, pThread->data);
	}
	return 0;
}

	void *
CiOSPlatform::createThread(s32 (*thread_func)(void *, void *), void *data)
{
	PF_THREAD * thread = new PF_THREAD;
	thread->data = data;
	thread->thread_func = thread_func;
	thread->result = 0;
	pthread_create(&(thread->id), 0, ThreadProc, thread);
	return thread;
}

	void
CiOSPlatform::exitThread(void *hThread, s32 status)
{
	PF_THREAD * pThread = (PF_THREAD *)hThread;
	longjmp(pThread->jmp, status);
}

	bool
CiOSPlatform::watchThread(void *hThread, s32 *status)
{
	PF_THREAD * pThread = (PF_THREAD *)hThread;
	if(pthread_kill(pThread->id, 0) != ESRCH) {
		// スレッドが終了していない
		return true;
	}
	// スレッドは終了しているので、終了コードを *status に返す
	*status = pThread->result;
	return false;   // 終了している
}

	void
CiOSPlatform::deleteThread(void * hThread)
{
	PF_THREAD * pThread = (PF_THREAD *)hThread;
	pthread_join(pThread->id, 0);
	delete pThread;
}

	void
CiOSPlatform::breakThread(void * hThread)
{
	PF_THREAD * pThread = (PF_THREAD *)hThread;
	pthread_kill(pThread->id, SIGKILL);
}

	int
CiOSPlatform::genUserID(char * retBuf, int maxlen)
{
	NSString *uuidString = nil;
	CFUUIDRef uuid = CFUUIDCreate(0);
	if(uuid) {
		uuidString = (NSString *)CFUUIDCreateString(0, uuid);
		CFRelease(uuid);
	}
	const char * cstrUUID = [uuidString UTF8String];
	int i;
	for(i = 0; i < maxlen - 1 && cstrUUID[i]; i++) {
		retBuf[i] = cstrUUID[i];
	}
	retBuf[i] = 0;
	if( uuidString ) [uuidString release];	// 2012.12.12  解放処理追加
	return i;
}

	int
CiOSPlatform::genUserPW(const char * salt, char * retbuf, int maxlen)
{
	char buf[1024];
	time_t tm;
	int rnd = rand();
	time(&tm);

	sprintf(buf, "%d.%ld.%s", rnd, tm, salt);
	return sha512(buf, retbuf, maxlen);
}

	int
CiOSPlatform::sha512(const char * string, char * buf, int maxlen)
{
	size_t len = strlen(string);
	NSData * data = [NSData dataWithBytes:string length:len];
	uint8_t digest[CC_SHA512_DIGEST_LENGTH];
	CC_SHA512(data.bytes, data.length, digest);
	NSMutableString * output = [NSMutableString stringWithCapacity:CC_SHA512_DIGEST_LENGTH * 2];
	for(int i = 0; i < CC_SHA512_DIGEST_LENGTH; i++) {
		[output appendFormat:@"%02x",digest[i]];
	}

	const char * passwd = [output UTF8String];
	int i;
	for(i = 0; i < maxlen - 1 && passwd[i]; i++) {
		buf[i] = passwd[i];
	}
	buf[i] = 0;
	return i;
}

	bool
CiOSPlatform::readyDevID()
{
	CiOSSysResource& sysRes = CiOSSysResource::getInstance();
	return sysRes.isReceived();
}

	int
CiOSPlatform::getDevID(char * retBuf, int maxlen)
{
	CiOSSysResource& sysRes = CiOSSysResource::getInstance();
	if(sysRes.isReceived()) {
		return sysRes.getDevID(retBuf, maxlen);
	}
	return 0;
}

void
CiOSPlatform::exitGame()
{
}

	bool
CiOSPlatform::setKeyChain(const char * service_name, const char * key, const char * value)
{
	bool result = true;
	size_t len = strlen(value);
	NSString * service = [NSString stringWithUTF8String:service_name];
	NSString * nskey = [NSString stringWithUTF8String:key];

	NSMutableDictionary * attributes = nil;
	NSMutableDictionary * query = [NSMutableDictionary dictionary];
	NSData * valueData = [NSData dataWithBytes:value length:len];

	[query setObject:(id)kSecClassGenericPassword forKey:(id)kSecClass];
	[query setObject:(id)nskey forKey:(id)kSecAttrAccount];
	[query setObject:service forKey:(id)kSecAttrService];

	OSStatus err = SecItemCopyMatching((CFDictionaryRef)query, 0);
	if(err == noErr) {
		// update Item
		attributes = [NSMutableDictionary dictionary];
		[attributes setObject:valueData forKey:(id)kSecValueData];
		[attributes setObject:[NSDate date] forKey:(id)kSecAttrModificationDate];
		err = SecItemUpdate((CFDictionaryRef)query, (CFDictionaryRef)attributes);
		if(err != noErr) {
			result = false;
		}
	} else if(err == errSecItemNotFound) {
		// new Item
		attributes = [NSMutableDictionary dictionary];
		[attributes setObject:(id)kSecClassGenericPassword forKey:(id)kSecClass];
		[attributes setObject:(id)nskey forKey:(id)kSecAttrAccount];
		[attributes setObject:service forKey:(id)kSecAttrService];
		[attributes setObject:valueData forKey:(id)kSecValueData];

		err = SecItemAdd((CFDictionaryRef)attributes, 0);
		if(err != noErr) {
			result = false;
		}
	} else {
		result = false;
	}

	// キーチェーンが消えた場合に備えて UserDefaults にも保存しておく
	NSUserDefaults * defaults = [NSUserDefaults standardUserDefaults];
	[defaults setObject:[NSString stringWithUTF8String:value] forKey:nskey];
	[defaults synchronize];
	return result;
}

	int
CiOSPlatform::getKeyChain(const char * service_name, const char * key, char * retBuf, int maxlen)
{
	NSString * service = [NSString stringWithUTF8String:service_name];
	NSString * nskey = [NSString stringWithUTF8String:key];

	NSMutableDictionary * query = [NSMutableDictionary dictionary];

	[query setObject:(id)kSecClassGenericPassword forKey:(id)kSecClass];
	[query setObject:(id)nskey forKey:(id)kSecAttrAccount];
	[query setObject:service forKey:(id)kSecAttrService];
	[query setObject:(id)kCFBooleanTrue forKey:(id)kSecReturnData];

	NSUserDefaults * defaults = [NSUserDefaults standardUserDefaults];
	NSData * valueData = nil;
	OSStatus err = SecItemCopyMatching((CFDictionaryRef)query, (CFTypeRef *)&valueData);
	int i = 0;
	if(err == noErr) {
		NSString * ns_value = [[[NSString alloc] initWithData:valueData encoding:NSUTF8StringEncoding] autorelease];
		const char * value = [ns_value UTF8String];
		for(i = 0; i < maxlen - 1 && value[i]; i++) retBuf[i] = value[i];
		retBuf[i] = 0;
		// UserDefaults にも保存しておく
		[defaults setObject:ns_value forKey:nskey];
		if ([defaults synchronize]) {
			NSLog(@"apptransfer %@ userdefaults store success", nskey);
		}
		NSLog(@"apptransfer key chain %@ = %@", nskey, ns_value);
	} else {
		// キーチェーンになければ UserDefaults から復元する
		NSLog(@"apptransfer %@ do not exsits in keychain ", nskey);
		NSString * ns_value = [defaults stringForKey:nskey];
		if (ns_value) {
			NSLog(@"apptransfer %@ exsits in userdefaults ", nskey);
			if (setKeyChain(service_name, key, [ns_value UTF8String])) {
				NSLog(@"apptransfer %@ store in keychain success", nskey);
			}
			const char * value = [ns_value UTF8String];
			for(i = 0; i < maxlen - 1 && value[i]; i++) retBuf[i] = value[i];
			retBuf[i] = 0;
		}
		NSLog(@"apptransfer %@ = %@", nskey, ns_value);
	}

	// 2012.12.11  解放追加
	if( valueData ) [valueData release];

	return i;
}

	bool
CiOSPlatform::delKeyChain(const char * service_name, const char * key)
{
	bool result = true;
	NSString * service = [NSString stringWithUTF8String:service_name];
	NSString * nskey = [NSString stringWithUTF8String:key];

	NSMutableDictionary * attributes = nil;
	NSMutableDictionary * query = [NSMutableDictionary dictionary];

	[query setObject:(id)kSecClassGenericPassword forKey:(id)kSecClass];
	[query setObject:(id)nskey forKey:(id)kSecAttrAccount];
	[query setObject:service forKey:(id)kSecAttrService];

	OSStatus err = SecItemCopyMatching((CFDictionaryRef)query, 0);
	if(err == noErr) {
		// update Item
		attributes = [NSMutableDictionary dictionary];
		[attributes setObject:[NSDate date] forKey:(id)kSecAttrModificationDate];
		err = SecItemDelete((CFDictionaryRef)query);
		if(err != noErr) {
			result = false;
		}
	}
	[[NSUserDefaults standardUserDefaults] removeObjectForKey:nskey];
	[[NSUserDefaults standardUserDefaults] synchronize];
	return result;

}

	bool
CiOSPlatform::setSecureDataID(const char * service_name, const char * user_id)
{
	return setKeyChain(service_name, "user_id", user_id);
}

	bool
CiOSPlatform::setSecureDataPW(const char * service_name, const char * passwd)
{
	return setKeyChain(service_name, "passwd", passwd);
}

	bool
CiOSPlatform::setDeviceToken(const char * token)
{
	return setKeyChain("deviceToken", "deviceToken", token);
}

	bool
CiOSPlatform::setRemoteToken(const char * token)
{
	return setKeyChain("remoteToken", "remoteToken", token);
}

	int
CiOSPlatform::getSecureDataID(const char * service_name, char * retBuf, int maxlen)
{
	return getKeyChain(service_name, "user_id", retBuf, maxlen);
}

	int
CiOSPlatform::getDeviceToken(char * retBuf, int maxlen)
{
	return getKeyChain("deviceToken", "deviceToken", retBuf, maxlen);
}

	int
CiOSPlatform::getRemoteToken(char * retBuf, int maxlen)
{
	return getKeyChain("remoteToken", "remoteToken", retBuf, maxlen);
}

	int
CiOSPlatform::getSecureDataPW(const char * service_name, char * retBuf, int maxlen)
{
	return getKeyChain(service_name, "passwd", retBuf, maxlen);
}

	bool
CiOSPlatform::delSecureDataID(const char *service_name)
{
	return delKeyChain(service_name, "user_id");
}

	bool
CiOSPlatform::delSecureDataPW(const char *service_name)
{
	return delKeyChain(service_name, "passwd");
}

void
CiOSPlatform::setUserDefaults(const char* key, bool value)
{
	NSUserDefaults* defaults = [NSUserDefaults standardUserDefaults];
	[defaults setBool:value forKey:[NSString stringWithUTF8String:key]];
}

bool
CiOSPlatform::getUserDefaults(const char* key)
{
	NSUserDefaults* defaults = [NSUserDefaults standardUserDefaults];
	return [defaults boolForKey:[NSString stringWithUTF8String:key]];
}

void
CiOSPlatform::setUserDefaults(const char* key, const char* value)
{
	NSUserDefaults* defaults = [NSUserDefaults standardUserDefaults];
	[defaults setValue:[NSString stringWithUTF8String:value] forKey:[NSString stringWithUTF8String:key]];
}

void
CiOSPlatform::getUserDefaults(const char* key, char* buffer, int maxLength)
{
	NSUserDefaults* defaults = [NSUserDefaults standardUserDefaults];
	const char* value = [[defaults stringForKey:[NSString stringWithUTF8String:key]] UTF8String];
	if (value) {
		strncpy(buffer, value, maxLength);
	}
}

bool
CiOSPlatform::getGyroPolar(float* azimuth, float* elevation)
{
	IMotionManager* motionManager = IMotionManager::getInstance();
	if (azimuth) {
		*azimuth = motionManager->getAzimuth();
	}
	if (elevation) {
		*elevation = motionManager->getElevation();
	}
	return true;
}

	void
CiOSPlatform::initStoreTransactionObserver(void)
{
	[[SKPaymentQueue defaultQueue] addTransactionObserver: m_pViewController];
}

	void
CiOSPlatform::releaseStoreTransactionObserver(void)
{
	[[SKPaymentQueue defaultQueue] removeTransactionObserver: m_pViewController];
}
	void
CiOSPlatform::buyStoreItems(const char *item_id)
{
	// item-id が item_id に const char * の配列としてnumで指定された数だけ渡されている。
	NSSet * set = [NSSet set];

    const char * utf8_id = item_id;

    NSString * str_id = [NSString stringWithUTF8String:utf8_id];
    set = [set setByAddingObject:str_id];

	SKProductsRequest * productsRequest = [[SKProductsRequest alloc] initWithProductIdentifiers:set];
	productsRequest.delegate = m_pViewController;
	[productsRequest start];

	m_storeState.m_mode = STORE_BUY_PRODUCTS;
	m_storeState.m_count = 1;
	m_storeState.m_currency = false;
}

	void
CiOSPlatform::getStoreProducts(const char* json, bool currency_mode)
{
	// item-id が item_id に const char * の配列としてnumで指定された数だけ渡されている。
	NSSet* set = [NSSet set];
	CKLBJsonItem* root = CKLBJsonItem::ReadJsonData(json,
			strlen(json));
	int product_count = 0;
	if (root)
	{
		CKLBJsonItem* child = root->child();
		while (child)
		{
			const char* utf8_id = child->getString();
			if (utf8_id)
			{
				NSString* str_id = [NSString stringWithUTF8String:utf8_id];
				set = [set setByAddingObject:str_id];
				++product_count;
			}
			child = child->next();
		}
	}

	SKProductsRequest * productsRequest = [[SKProductsRequest alloc] initWithProductIdentifiers:set];
	productsRequest.delegate = m_pViewController;
	[productsRequest start];

	m_storeState.m_mode = STORE_GET_PRODUCTS;
	m_storeState.m_count = product_count;
	m_storeState.m_currency = currency_mode;
}

	void
CiOSPlatform::finishStoreTransaction(const char * receipt)
{
	[(ViewController *)m_pViewController finishStoreTransaction:[NSString stringWithFormat:@"%s", receipt]];
}

	void
CiOSPlatform::failedStoreKitRequest()
{
	// 商品情報が取れなかったことをゲームに通知する
	if (m_storeState.m_mode == STORE_GET_PRODUCTS) {
		CPFInterface::getInstance().client().controlEvent(IClientRequest::E_STORE_GET_PRODUCTS_FAILED, 0, 0, 0, 0, 0);
	} else if (m_storeState.m_mode == STORE_BUY_PRODUCTS) {
		CPFInterface::getInstance().client().controlEvent(IClientRequest::E_STORE_FAILED, 0, 0, 0, 0, 0);
	}
}

	void
CiOSPlatform::responseStoreKitProducts(SKProductsResponse* response, ViewController* viewController)
{
	if (m_storeState.m_count <= 0 || [response.products count] == 0) {
		failedStoreKitRequest();
		return;
	}

	// 購入なのか、リストが欲しいだけなのかによって処理分離.
	// 購入の場合は、トランザクションを貼ってpaymentの処理へ移行.
	// リスト取得の場合はリストをLuaに渡しcallbackを起動する.
	if (m_storeState.m_mode == STORE_GET_PRODUCTS)
	{
		/*
		   [{"id":"id","title":"title","description:"description","price":"price"},{"id":"id","title":"title","description:"description","price":"price"},...]
		 */
		NSNumberFormatter *numberFormatter = [[NSNumberFormatter alloc] init];
		[numberFormatter setFormatterBehavior:NSNumberFormatterBehavior10_4];

		if (m_storeState.m_currency)
		{
			[numberFormatter setNumberStyle:NSNumberFormatterCurrencyStyle];
		}

		NSMutableString *jsonString = [NSMutableString stringWithString:@"["];
		int idx = 0;
		for (SKProduct* product in response.products) {
			if (idx > 0) {
				[jsonString appendString:@","];
			}
			++idx;
			[numberFormatter setLocale:product.priceLocale];

			NSString *identifier = product.productIdentifier;
			NSString *title = product.localizedTitle;
			NSString *description = product.description;
			NSString *price = [numberFormatter stringFromNumber:product.price];
			NSString *entry = [NSString stringWithFormat:@"{\"id\":\"%@\",\"title\":\"%@\",\"description\":\"%@\",\"price\":\"%@\"}", identifier, title, description, price];
			[jsonString appendString:entry];
		}

		[numberFormatter release];

		[jsonString appendString:@"]"];

		NSData * json = [jsonString dataUsingEncoding:NSUTF8StringEncoding];
		IClientRequest& cli = CPFInterface::getInstance().client();
		cli.controlEvent(IClientRequest::E_STORE_GET_PRODUCTS,
				0,
				json.length + 1,
				(void *)[jsonString cStringUsingEncoding:NSUTF8StringEncoding],
				0,
				0);

		[SDKWrapper onGetProducts:response];
	}
	else if (m_storeState.m_mode == STORE_BUY_PRODUCTS)
	{
		// 購入処理開始
		for(SKProduct * product in response.products) {
			SKPayment * payment = [SKPayment paymentWithProduct:product];
			[[SKPaymentQueue defaultQueue] addPayment:payment];
		}
	}
}

void*	CiOSPlatform::allocMutex	()
{
	pthread_mutex_t* pSection = new pthread_mutex_t();
	if (pSection) {
		if (pthread_mutex_init(pSection, NULL)) {
			delete pSection;
			return NULL;
		}
	}
	return pSection;
}

void	CiOSPlatform::freeMutex		(void* mutex)
{
	if (mutex) {
		pthread_mutex_t* pSection = (pthread_mutex_t*)mutex;
		pthread_mutex_destroy(pSection); // Error handling useless here.
		delete pSection;
	}
}

void	CiOSPlatform::mutexLock		(void* mutex)
{
	if (mutex) {
		pthread_mutex_t* pSection = (pthread_mutex_t*)mutex;
		pthread_mutex_lock(pSection);
	}
}

void	CiOSPlatform::mutexUnlock	(void* mutex)
{
	if (mutex) {
		pthread_mutex_t* pSection = (pthread_mutex_t*)mutex;
		pthread_mutex_unlock(pSection);
	}
}

struct EventMutex {
	pthread_mutex_t		mutex;
	pthread_cond_t		cond;
};

void*	CiOSPlatform::allocEventLock()
{
	EventMutex* pEvent = new EventMutex();
	if (pEvent) {
		bool err = false;
		if (pthread_mutex_init(&pEvent->mutex, NULL) == 0) {
			if (pthread_cond_init(&pEvent->cond, NULL) == 0) {
				// Do nothing.
			} else {
				pthread_mutex_destroy(&pEvent->mutex);
				err = true;
			}
		} else {
			err = true;
		}

		if (err) {
			delete pEvent;
			pEvent = NULL;
		}
	}
	return pEvent;
}

void	CiOSPlatform::freeEventLock	(void* lock)
{
	EventMutex* pEvent = (EventMutex*)lock;
	if (pEvent) {
		pthread_mutex_destroy	(&pEvent->mutex);
		pthread_cond_destroy	(&pEvent->cond);
	}
}

void	CiOSPlatform::eventSleep(void* lock)
{
	EventMutex* pEvent = (EventMutex*)lock;
	if (pEvent) {
		// Own mutex [Lock]
		pthread_mutex_lock		(&pEvent->mutex);
		// [Unlock] and go to [Sleep], atomically.
		pthread_cond_wait		(&pEvent->cond, &pEvent->mutex);
		// [Lock] on wake up.

		// [Unlock] again.
		pthread_mutex_unlock	(&pEvent->mutex);
	}
}

void	CiOSPlatform::eventWakeup(void* lock)
{
	EventMutex* pEvent = (EventMutex*)lock;
	if (pEvent) {
		// Own mutex [Lock]
		pthread_mutex_lock		(&pEvent->mutex);

		pthread_cond_broadcast	(&pEvent->cond);

		// [Unlock] again.
		pthread_mutex_unlock	(&pEvent->mutex);
	}
}

void	CiOSPlatform::forbidSleep(bool is_forbidden)
{
    [UIApplication sharedApplication].idleTimerDisabled = is_forbidden;
}

float	CiOSPlatform::getDeviceScale()
{
	return 1.0f;
}

void	CiOSPlatform::quitGame()
{
}

void*		CiOSPlatform::ifopen	(const char* name, const char* mode) {
	return fopen(name, mode);
}

void		CiOSPlatform::ifclose	(void* file) {
    if (file) {
        fclose((FILE*)file);
    }
}

int			CiOSPlatform::ifseek	(void* file, long int offset, int origin) {
	return fseek((FILE*)file,offset,origin);
}

u32			CiOSPlatform::ifread	(void* ptr, u32 size, u32 count, void* file ) {
	return fread(ptr, size, count, (FILE*)file);
}

u32			CiOSPlatform::ifwrite	(const void * ptr, u32 size, u32 count, void* file) {
	return fwrite(ptr, size, count, (FILE*)file);
}

int			CiOSPlatform::ifflush	(void* file) {
	return fflush((FILE*)file);
}

long int	CiOSPlatform::iftell	(void* file) {
	return ftell((FILE*)file);
}

bool CiOSPlatform::icreateEmptyFile(const char* name) {
	FILE* f = fopen(name,"a");
	if (f) {
		fclose(f);
		return true;
	}
	return false;
}

void
CiOSPlatform::copyToClipboard(const char* text)
{
	[[UIPasteboard generalPasteboard] setValue:[NSString stringWithUTF8String:text]
							 forPasteboardType:@"public.utf8-plain-text"];
}

void
CiOSPlatform::beforeAssertFunction(const char* functionName, bool request)
{
	// App Tracking Transparency の許可状態を取得 (必要なら許可を求める)
	if (@available(iOS 14, *)) {
		if (!request) {
			ATTrackingManagerAuthorizationStatus status = [ATTrackingManager trackingAuthorizationStatus];
			CKLBScriptEnv::getInstance().call_cbInt(functionName, status);
		} else {
			[ATTrackingManager requestTrackingAuthorizationWithCompletionHandler:^(ATTrackingManagerAuthorizationStatus status) {
				CKLBScriptEnv::getInstance().call_cbInt(functionName, status);
			}];
		}
	} else {
		CKLBScriptEnv::getInstance().call_cbInt(functionName, 3);
	}
}

void
CiOSPlatform::addExtMsg(const char* key, const char* value, bool sendImmediately)
{
	[[BacktraceExtension sharedInstance] stockAdditionalInfo:key value:value isWithEncryption:sendImmediately];
}

void
CiOSPlatform::sendException(const char* message)
{
	[[BacktraceExtension sharedInstance] sendException:message];
}

void
CiOSPlatform::leaveBreadcrumb(const char* message)
{
	[[BacktraceExtension sharedInstance] leaveBreadcrumb:message];
}

double
CiOSPlatform::getUsedMemorySize()
{
	if (host_statistics(s_hostPort, HOST_VM_INFO, (host_info_t)&s_vmStatistics, &s_vmStatisticsCount) != KERN_SUCCESS) {
		return 0.0;
	}
	return (s_vmStatistics.free_count * vm_page_size) / 1048576.0;
}

double
CiOSPlatform::getFreeMemorySize()
{
	if (host_statistics(s_hostPort, HOST_VM_INFO, (host_info_t)&s_vmStatistics, &s_vmStatisticsCount) != KERN_SUCCESS) {
		return 0.0;
	}
	return ((s_vmStatistics.active_count + s_vmStatistics.inactive_count + s_vmStatistics.wire_count) * vm_page_size) / 1048576.0;
}

void
CiOSPlatform::requestExtensionEvent(const char* eventName, void* arguments)
{
	NSString* name = [[[NSString alloc] initWithUTF8String:eventName] autorelease];
	[[KLBPlaygroundExtension sharedInstance] onExtensionEventRequest:name data:arguments];
}

void
CiOSPlatform::savePng2Album(const char* path)
{
	UIImage* image = [UIImage imageWithContentsOfFile:[NSString stringWithUTF8String:path]];
	UIImageWriteToSavedPhotosAlbum(image, nil, nil, nil);
}

void
CiOSPlatform::getDateTimeNow(char* buffer, int bufferSize)
{
	NSTimeZone* timeZone = [NSTimeZone timeZoneWithAbbreviation:@"JST"];
	NSDate* now = [[[NSDate alloc] init] autorelease];
	NSCalendar* calendar = [NSCalendar currentCalendar];
	[calendar setTimeZone:timeZone];
	NSDateComponents* components = [calendar components:(NSCalendarUnitYear | NSCalendarUnitMonth | NSCalendarUnitDay |
														 NSCalendarUnitHour | NSCalendarUnitMinute | NSCalendarUnitSecond)
											   fromDate:now];
	NSString* dateTime = [NSString stringWithFormat:@"%04ld-%02ld-%02ld-%02ld-%02ld-%02ld",
						  (long)[components year], (long)[components month], (long)[components day],
						  (long)[components hour], (long)[components minute], (long)[components second]];
	int length = [dateTime length];
	length = MIN(length, bufferSize - 1);
	strncpy(buffer, [dateTime UTF8String], length);
	buffer[length] = '\0';
}

void
CiOSPlatform::setIdleTimerActivity(bool active)
{
	[[UIApplication sharedApplication] setIdleTimerDisabled:!active];
}

double
CiOSPlatform::getUNIXTimeNow()
{
	return [[NSDate date] timeIntervalSince1970];
}

int
CiOSPlatform::irename(const char* oldName, const char* newName)
{
	const char* oldPath = getFullPath(oldName, NULL);
	const char* newPath = getFullPath(newName, NULL);
	int result = rename(oldPath, newPath);
	KLBDELETEA(oldPath);
	KLBDELETEA(newPath);
	return result;
}

bool
CiOSPlatform::publicKeyVerify(unsigned char* message, int messageLength,
							  unsigned char* signature, int signatureLength)
{
	bool result = false;
	unsigned char* certificate = new unsigned char[sizeof(s_publicKey)];
	memcpy(certificate, s_publicKey, sizeof(s_publicKey));
	NSData* certificateData = [[NSData alloc] initWithBytes:certificate length:sizeof(s_publicKey)];
	if (certificateData) {
		SecCertificateRef cert = SecCertificateCreateWithData(kCFAllocatorDefault, (CFDataRef)certificateData);
		if (cert) {
			CFArrayRef certs = CFArrayCreate(NULL, (const void**)&cert, 1, NULL);
			SecPolicyRef policy = SecPolicyCreateBasicX509();
			SecTrustRef trust = NULL;
			if (SecTrustCreateWithCertificates(certs, policy, &trust) == noErr) {
				SecKeyRef publicKey = SecTrustCopyPublicKey(trust);
				if (publicKey) {
					uint8_t digest[CC_SHA1_DIGEST_LENGTH];
					CC_SHA1(message, messageLength, digest);
					result = SecKeyRawVerify(publicKey, kSecPaddingPKCS1SHA1,
											 digest, CC_SHA1_DIGEST_LENGTH,
											 signature, signatureLength) == noErr;
					CFRelease(publicKey);
				}
				CFRelease(trust);
			}
			CFRelease(policy);
			CFRelease(certs);
			CFRelease(cert);
		}
		[certificateData release];
	}
	delete [] certificate;
	return result;
}

int
CiOSPlatform::publicKeyEncrypt(unsigned char* input, int inputLength,
							   unsigned char* output, int outputLength)
{
	int result;
	unsigned char* certificate = new unsigned char[sizeof(s_publicKey)];
	memcpy(certificate, s_publicKey, sizeof(s_publicKey));
	NSData* certificateData = [[NSData alloc] initWithBytes:certificate length:sizeof(s_publicKey)];
	if (!certificateData) {
		result = -1;
	} else {
		SecCertificateRef cert = SecCertificateCreateWithData(kCFAllocatorDefault, (CFDataRef)certificateData);
		if (!cert) {
			result = -2;
		} else {
			CFArrayRef certs = CFArrayCreate(NULL, (const void**)&cert, 1, NULL);
			SecPolicyRef policy = SecPolicyCreateBasicX509();
			SecTrustRef trust = NULL;
			if (SecTrustCreateWithCertificates(certs, policy, &trust) != noErr) {
				result = -3;
			} else {
				SecKeyRef publicKey = SecTrustCopyPublicKey(trust);
				if (!publicKey) {
					result = -5;
				} else {
					size_t blockSize = SecKeyGetBlockSize(publicKey);
					if (blockSize > (size_t)outputLength) {
						result = -6;
					} else {
						uint8_t* encrypted = new uint8_t[blockSize];
						size_t encryptedLength = blockSize;
						if (SecKeyEncrypt(publicKey, kSecPaddingPKCS1, input, inputLength,
										  encrypted, &encryptedLength) != noErr) {
							result = -7;
						} else {
							result = encryptedLength;
							memcpy(output, encrypted, encryptedLength);
						}
						delete [] encrypted;
					}
					CFRelease(publicKey);
				}
				CFRelease(trust);
			}
			CFRelease(policy);
			CFRelease(certs);
			CFRelease(cert);
		}
		[certificateData release];
	}
	delete [] certificate;
	return result;
}

bool
CiOSPlatform::getRandomBytes(unsigned char* output, int length)
{
	return SecRandomCopyBytes(kSecRandomDefault, length, output) == 0;
}

int
CiOSPlatform::encryptAES128CBC(unsigned char* output, int outputLength,
							   const char* input, int inputLength,
							   const char* key, int keyLength)
{
	if (keyLength < kCCKeySizeAES128) {
		return -3;
	}
	if (outputLength < kCCBlockSizeAES128) {
		return -2;
	}
	// 先頭に IV を置く
	getRandomBytes(output, kCCBlockSizeAES128);
	size_t encryptedLength = 0;
	CCCryptorStatus status = CCCrypt(kCCEncrypt, kCCAlgorithmAES128, kCCOptionPKCS7Padding,
									 key, kCCKeySizeAES128, output,
									 input, inputLength,
									 output + kCCBlockSizeAES128, outputLength - kCCBlockSizeAES128,
									 &encryptedLength);
	if (status != kCCSuccess) {
		return -1;
	}
	return encryptedLength + kCCBlockSizeAES128;
}

int
CiOSPlatform::decryptAES128CBC(unsigned char* output, int outputLength,
							   const char* input, int inputLength,
							   const char* key, int keyLength)
{
	if (keyLength < kCCKeySizeAES128) {
		return -3;
	}
	if (inputLength < kCCBlockSizeAES128) {
		return -2;
	}
	// 先頭の IV を使う
	size_t decryptedLength = 0;
	CCCryptorStatus status = CCCrypt(kCCDecrypt, kCCAlgorithmAES128, kCCOptionPKCS7Padding,
									 key, kCCKeySizeAES128, input,
									 input + kCCBlockSizeAES128, inputLength - kCCBlockSizeAES128,
									 output, outputLength,
									 &decryptedLength);
	if (status != kCCSuccess) {
		return -1;
	}
	return decryptedLength;
}

@implementation ConnectionDataDelegate

- (id)init
{
	self = [super init];
	[self setCancelled:NO];
	[self setFailed:NO];
	[self setDltotal:0];
	[self setDlnow:0];
	return self;
}

- (void)connection:(NSURLConnection *)connection didReceiveResponse:(NSURLResponse *)response
{
	NSHTTPURLResponse* httpResponse = (NSHTTPURLResponse*)response;
	[self setStatus_code:[httpResponse statusCode]];
	for (NSString* key in [httpResponse allHeaderFields]) {
		NSString* line = [NSString stringWithFormat:@"%@: %@", key, [[httpResponse allHeaderFields] objectForKey:key]];
		if ([self headerReceive_func]([line UTF8String], 1, [line length], [self ctx]) != [line length]) {
			[connection cancel];
			[self setCancelled:YES];
			[self finish]();
			return;
		}
	}
	[self setDltotal:([httpResponse expectedContentLength] > 0) ? [httpResponse expectedContentLength] : 0];
}

- (void)connection:(NSURLConnection *)connection didReceiveData:(NSData *)data
{
	self.dlnow += [data length];
	if ([self progress_func]([self ctx], [self dltotal], [self dlnow], 0, 0)
	 || [self write_func]([data bytes], 1, [data length], [self ctx]) != [data length]) {
		[connection cancel];
		[self setCancelled:YES];
		[self finish]();
	}
}

- (void)connection:(NSURLConnection *)connection didFailWithError:(NSError *)error
{
	[self setFailed:YES];
	[self setError_code:[error code]];
	[self finish]();
}

- (void)connectionDidFinishLoading:(NSURLConnection *)connection
{
	[self finish]();
}

- (NSCachedURLResponse *)connection:(NSURLConnection *)connection willCacheResponse:(NSCachedURLResponse *)cachedResponse
{
	return nil;
}

@end

@implementation SessionDataDelegate

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)dataTask didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition disposition))completionHandler
{
	NSHTTPURLResponse* httpResponse = (NSHTTPURLResponse*)response;
	[self setStatus_code:[httpResponse statusCode]];
	for (NSString* key in [httpResponse allHeaderFields]) {
		NSString* line = [NSString stringWithFormat:@"%@: %@", key, [[httpResponse allHeaderFields] objectForKey:key]];
		if ([self headerReceive_func]([line UTF8String], 1, [line length], [self ctx]) != [line length]) {
			[self setCancelled:YES];
			completionHandler(NSURLSessionResponseCancel);
			return;
		}
	}
	[self setDltotal:([httpResponse expectedContentLength] > 0) ? [httpResponse expectedContentLength] : 0];
	completionHandler(NSURLSessionResponseAllow);
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)dataTask didReceiveData:(NSData *)data
{
	self.dlnow += [data length];
	if ([self progress_func]([self ctx], [self dltotal], [self dlnow], 0, 0)
	 || [self write_func]([data bytes], 1, [data length], [self ctx]) != [data length]) {
		[self setCancelled:YES];
		[dataTask cancel];
	}
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error
{
	if (error) {
		[self setFailed:YES];
		[self setError_code:[error code]];
	}
	[self finish]();
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)dataTask willCacheResponse:(NSCachedURLResponse *)proposedResponse completionHandler:(void (^)(NSCachedURLResponse *cachedResponse))completionHandler
{
	completionHandler(nil);
}

@end

//================================================
// HTTP transport
bool
CiOSPlatform::globalInitHttpObject()
{
	return true;
}

void
CiOSPlatform::globalCleanupHttpObject()
{
}

CurlObjectInternal*
CiOSPlatform::initHttpObject()
{
	HttpObject* operation;
	if (floor(NSFoundationVersionNumber) <= NSFoundationVersionNumber_iOS_6_1) {
		operation = new HttpObjectC;
	} else {
		operation = new HttpObjectS;
	}
	return (CurlObjectInternal*)operation;
}

void
CiOSPlatform::resetHttpObject(CurlObjectInternal* operation)
{
	((HttpObject*)operation)->reset();
}

void
CiOSPlatform::cleanupHttpObject(CurlObjectInternal* operation)
{
	delete (HttpObject*)operation;
}

int
CiOSPlatform::performHttpObject(CurlObjectInternal* operation)
{
	return ((HttpObject*)operation)->perform();
}

void
CiOSPlatform::freeNetworkFormHeaders(CurlObjectInternal* operation)
{
}

void
CiOSPlatform::destroyNetworkOperation(CurlObjectInternal* operation)
{
}

void
CiOSPlatform::addHeaderHttpObject(CurlObjectInternal* operation, const char* header)
{
	((HttpObject*)operation)->appendHeader(header);
}

void
CiOSPlatform::setMethodPostHttpObject(CurlObjectInternal* operation)
{
	((HttpObject*)operation)->setPostFields();
}

void
CiOSPlatform::setPostFieldsHttpObject(CurlObjectInternal* operation, long contentLength, const void* data)
{
	((HttpObject*)operation)->setPostData(contentLength, data);
}

void
CiOSPlatform::formaddHttpObject(CurlObjectInternal* operation, const char* name,
                                 long contentLength, const void* data)
{
	((HttpObject*)operation)->addFormData(name, contentLength, data);
}

void
CiOSPlatform::setParamHttpObject(CurlObjectInternal* operation, const char* url,
                                     const char* proxy, void* callbackContext,
                                     void* progressCallback, void* headerCallback,
                                     void* writeCallback)
{
	((HttpObject*)operation)->setupConnection(url, proxy, callbackContext,
	                                          progressCallback, headerCallback, writeCallback);
}

long
CiOSPlatform::getStatusHttpObject(CurlObjectInternal* operation)
{
	return ((HttpObject*)operation)->getHttpCode();
}

void
CiOSPlatform::onKLabIdResult(int result, const char* keyValuePairs)
{
	if (m_browserCallback) {
		CKLBScriptEnv::getInstance().call_onKLabIdResult(
			m_browserCallback, result, keyValuePairs);
		delete [] m_browserCallback;
		m_browserCallback = 0;
	}
}

void
CiOSPlatform::dismissSafariViewController()
{
	if (m_pSafariViewController) {
		[m_pSafariViewController dismissViewControllerAnimated:YES completion:nil];
		m_pSafariViewController = nil;
	}
}

IMovieInterface*
CiOSPlatform::createMoviePlayer(const char* url, int width, int height)
{
	ImplementationMovie* movie = new ImplementationMovie();
	if (!movie->init(url, width, height)) {
		delete movie;
		return 0;
	}
	return movie;
}

void
CiOSPlatform::destroyMoviePlayer(IMovieInterface* player)
{
	delete player;
}
