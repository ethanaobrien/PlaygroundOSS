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
/*!
  ¥brief     iOS 用プラットフォーム側インタフェースクラス
  ¥file      CiOSPlatform.h
  */
#ifndef CiOSPlatform_h
#define CiOSPlatform_h

#import <UIKit/UIKit.h>
#import <StoreKit/StoreKit.h>
#import <SafariServices/SafariServices.h>
#import "ViewController.h"
#include "CPFInterface.h"
#include "FileSystem.h"
#include "CiOSWidget.h"
#include "EAGLView.h"

class CiOSFont
{
public:
	CiOSFont(int size, const char * fontName = 0, int weight = 3);
	virtual ~CiOSFont();

	void refreshSystemFont();

	inline UIFont * getFont() { return m_tFont; }
	inline UIFont * getFontScaled() { return m_tFontScaled; }
	inline const char * getFontname() { return m_fontname; }
	inline float getFontSize() { return m_scaledSize; }
private:
	UIFont  *   m_tFont;
	UIFont  *   m_tFontScaled;
	const char *  m_fontname;
	float       m_scaledSize;
	int         m_weight;
	float       m_size;

	static struct FONTLIST {
		const char * alias;
		const char * fontname;
	} ms_fontlist[];
};

class CiOSPlatform : public IPlatformRequest
{
	friend class CiOSWidget;
	friend class CiOSTextWidget;
	friend class CiOSFont;
	friend void assertFunction(int line, const char* file, const char* msg,...);

public:
	CiOSPlatform(UIViewController<UIAlertViewDelegate,SKProductsRequestDelegate,SKPaymentTransactionObserver,SFSafariViewControllerDelegate> * pViewController, EAGLView * pView, float scale);
    virtual ~CiOSPlatform();

	//! Use Encryption for disk I/O
	virtual bool useEncryption();    

    s64 nanotime();

    void detailedLogging(const char * basefile, const char * functionName, int lineNo, const char * format, ...);
    void logging(const char * format, ...);
	void validateEnvironment();

    // バンドルバージョン取得
    const char* getBundleVersion();
    const char* getBundleId();
    
    ITmpFile * openTmpFile(const char * tmpPath);
    int removeTmpFile(const char * tmpPath);
	virtual bool removeFileOrFolder	 (const char * filePath);
	virtual u32 getFreeSpaceExternalKB();
	virtual u32 getPhysicalMemKB	 ();
	void excludePathFromBackup(const char * fullpath);

	bool isSafeAreaScreen();
	int getMaxFrameRate();
	bool setFrameRate(int frameRate);
	void getSafeAreaInset(float* insets);

	char* getDeviceIntegrityInfo(const char* request);

    // ファイルシステム
    IReadStream * openReadStream(const char * filename, bool decrypt, u32 mode = 0);
    IReadStream * openWriteStream(const char * filename, bool encrypt, u32 mode = 0);

	virtual void*		ifopen	(const char* name, const char* mode);
	virtual void		ifclose	(void* file);
	virtual int			ifseek	(void* file, long int offset, int origin);
	virtual u32			ifread	(void* ptr, u32 size, u32 count, void* file );
	virtual u32			ifwrite	(const void * ptr, u32 size, u32 count, void* file);
	virtual int			ifflush	(void* file);
	virtual long int	iftell	(void* file);
	virtual bool		icreateEmptyFile(const char* name);
	virtual int			irename(const char* oldName, const char* newName);

    //! 経過時間を取得(sec)
    s64 getElapsedTime(void);

    //! フォント取得
    void * getFont(int size, const char * fontName = 0);
    void * getFontSystem();

    //! フォント破棄
    void deleteFont(void * pFont);
    void deleteFontSystem(void * pFont);

    void * getGLExtension(const char * ext);
    char * createRequestIdHeader();
    const char* getShaderExtension(int shaderType);

    // 環境上でのフルパス取得
    const char * getFullPath(const char * assetPath, bool * isReadOnly = NULL);
  
    //! 動作環境情報文字列を返す。
	const char * getPlatform();

	const char*	getLangCodeRAW();
	const char*	getCountryCodeRAW();
	const char*	getPreferredLangCodeRAW();

	//! OSコントロールの生成と破棄
	IWidget * createControl(IWidget::CONTROL type, int id,
			const char * caption, int x, int y, int width, int height, ...);
	void destroyControl(IWidget * pControl);

	bool callApplication(APP_TYPE type, ... );
	void clearCookies();

	void * createThread(s32 (*thread_func)(void * hThread, void * data), void * data);
	void exitThread(void * hThread, s32 status);
	bool watchThread(void * hThread, s32 * status);
	void deleteThread(void * hThread);
	void breakThread(void * hThread);

	int genUserID(char * retBuf, int maxlen);
	int genUserPW(const char * salt, char * retBuf, int maxlen);

	bool readyDevID();
	int getDevID(char * retBuf, int maxlen);
	void exitGame();

	bool setSecureDataID(const char * service_name, const char * user_id);
	bool setSecureDataPW(const char * service_name, const char * pw);
	bool setDeviceToken(const char * token);
	bool setRemoteToken(const char * token);
	int getSecureDataID(const char * service_name, char * retBuf, int maxlen);
	int getDeviceToken(char * retBuf, int maxlen);
	int getRemoteToken(char * retBuf, int maxlen);
	int getSecureDataPW(const char * service_name, char * retBuf, int maxlen);

	bool delSecureDataID(const char * service_name);
	bool delSecureDataPW(const char * service_name);

	void	setUserDefaults	(const char* key, bool value);
	bool	getUserDefaults	(const char* key);
	void	setUserDefaults	(const char* key, const char* value);
	void	getUserDefaults	(const char* key, char* buffer, int maxLength);

	bool getGyroPolar(float* azimuth, float* elevation);

	void initStoreTransactionObserver(void);
	void releaseStoreTransactionObserver(void);
	void buyStoreItems(const char * item_id);
	void getStoreProducts(const char* json, bool currency_mode);
	void finishStoreTransaction(const char *receipt);

	void failedStoreKitRequest();
	void responseStoreKitProducts(SKProductsResponse* response, ViewController* viewController);
	void onKLabIdResult(int result, const char* keyValuePairs);
	void dismissSafariViewController();

	virtual void*	allocMutex		();
	virtual void	freeMutex		(void* mutex);
	virtual void	mutexLock		(void* mutex);
	virtual void	mutexUnlock		(void* mutex);

	virtual void*	allocEventLock	();
	virtual void	freeEventLock	(void* lock);
	virtual void	eventSleep		(void* lock);
	virtual void	eventWakeup		(void* lock);

	void	forbidSleep		(bool is_forbidden);
	float	getDeviceScale	();
	void	quitGame		();

	void	copyToClipboard	(const char* text);

	void	beforeAssertFunction(const char* functionName, bool request = false);
	void	addExtMsg		(const char* key, const char* value, bool sendImmediately);
	void	sendException	(const char* message);
	void	leaveBreadcrumb	(const char* message);

	double	getUsedMemorySize();
	double	getFreeMemorySize();
	void	requestExtensionEvent(const char* eventName, void* arguments);
	void	savePng2Album	(const char* path);
	void	getDateTimeNow	(char* buffer, int bufferSize);
	void	setIdleTimerActivity(bool active);
	double	getUNIXTimeNow	();

	bool publicKeyVerify(unsigned char* message, int messageLength,
	                     unsigned char* signature, int signatureLength);
	int publicKeyEncrypt(unsigned char* input, int inputLength,
	                     unsigned char* output, int outputLength);
	bool getRandomBytes(unsigned char* output, int length);
	int encryptAES128CBC(unsigned char* output, int outputLength,
	                     const char* input, int inputLength,
	                     const char* key, int keyLength);
	int decryptAES128CBC(unsigned char* output, int outputLength,
	                     const char* input, int inputLength,
	                     const char* key, int keyLength);

	bool globalInitHttpObject();
	void globalCleanupHttpObject();
	CurlObjectInternal* initHttpObject();
	void resetHttpObject(CurlObjectInternal* operation);
	void cleanupHttpObject(CurlObjectInternal* operation);
	int performHttpObject(CurlObjectInternal* operation);
	void freeNetworkFormHeaders(CurlObjectInternal* operation);
	void destroyNetworkOperation(CurlObjectInternal* operation);
	void addHeaderHttpObject(CurlObjectInternal* operation, const char* header);
	void setMethodPostHttpObject(CurlObjectInternal* operation);
	void setPostFieldsHttpObject(CurlObjectInternal* operation, long contentLength, const void* data);
	void formaddHttpObject(CurlObjectInternal* operation, const char* name,
	                        long contentLength, const void* data);
	void setParamHttpObject(CurlObjectInternal* operation, const char* url,
	                            const char* proxy, void* callbackContext,
	                            void* progressCallback, void* headerCallback,
	                            void* writeCallback);
	long getStatusHttpObject(CurlObjectInternal* operation);

	IMovieInterface* createMoviePlayer(const char* url, int width, int height);
	void destroyMoviePlayer(IMovieInterface* player);

	bool	getSMode() { return false; }
	void	registerScriptSource(const char* source, int sourceSize, const char* sourceName) {}
	void	startAlertDialog( const char* title , const char* message ){};

	inline EAGLView * getView() const { return m_pView; }
	inline float getScale() const { return m_scale; }

	static CiOSPlatform * getInstance();

private:
	struct PF_THREAD {
		jmp_buf   jmp;
		pthread_t id;
		s32 (*thread_func)(void *, void *);
		void * data;
		s32 result;
	};
	static void * ThreadProc(void * data);

	bool setKeyChain(const char * service_name, const char * key, const char * value);
	int getKeyChain(const char * service_name, const char * key, char * retBuf, int maxlen);
	bool delKeyChain(const char * service_name, const char * key);

	int sha512(const char * string, char * buf, int maxlen);

	void                *   m_pReserved;
	UIViewController<SKProductsRequestDelegate,SKPaymentTransactionObserver,SFSafariViewControllerDelegate>    *   m_pViewController;
	EAGLView            *   m_pView;
	float                   m_scale;

	enum {
		STORE_NONE,
		STORE_BUY_PRODUCTS,
		STORE_GET_PRODUCTS
	};
	struct StoreState
	{
		int m_mode;
		int m_count;
		bool m_currency;
		const char* m_callback;
	} m_storeState;

	char                    m_platform[256];
	char                    m_countryCode[50];
	char                    m_languageCode[50];
	char                    m_preferredLanguageCode[50];

	float                   m_osVersion;
	char                    m_deviceIntegrityInfo[2048];

	SFSafariViewController      *   m_pSafariViewController;
	UIActivityViewController    *   m_pActivityViewController;
	const char                  *   m_browserCallback;
	bool                            m_isSafeAreaScreen;
	float                           m_safeAreaInset[4];

	static CiOSPlatform *   m_instance;
};


#endif
