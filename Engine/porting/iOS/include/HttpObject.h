/*!
  ¥brief     HTTP transport of the iOS platform (NSURLConnection / NSURLSession)
  ¥file      HttpObject.h

  The engine drives one HTTP request through the IPlatformRequest network
  calls with curl's semantics: headers, post fields or multipart form data,
  then a blocking perform that reports progress, received headers and body
  through curl-style callbacks. On iOS the request object is an HttpObject:
  HttpObjectC runs it on NSURLConnection, HttpObjectS on NSURLSession.
  */
#ifndef HttpObject_h
#define HttpObject_h

#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <string>
#include <vector>

// Callbacks with the signatures of curl's progress, header and write functions.
typedef int    (*HTTP_PROGRESS_FUNC)(void* ctx, double dltotal, double dlnow, double ultotal, double ulnow);
typedef size_t (*HTTP_RECEIVE_FUNC)(const void* ptr, size_t size, size_t nmemb, void* ctx);

@interface ConnectionDataDelegate : NSObject <NSURLConnectionDataDelegate>

@property void* ctx;
@property HTTP_PROGRESS_FUNC progress_func;
@property HTTP_RECEIVE_FUNC headerReceive_func;
@property HTTP_RECEIVE_FUNC write_func;
@property int status_code;
@property (copy) void (^finish)(void);
@property BOOL cancelled;
@property BOOL failed;
@property int error_code;
@property double dltotal;
@property NSUInteger dlnow;

@end

@interface SessionDataDelegate : NSObject <NSURLSessionDataDelegate>

@property void* ctx;
@property HTTP_PROGRESS_FUNC progress_func;
@property HTTP_RECEIVE_FUNC headerReceive_func;
@property HTTP_RECEIVE_FUNC write_func;
@property int status_code;
@property (copy) void (^finish)(void);
@property BOOL cancelled;
@property BOOL failed;
@property int error_code;
@property double dltotal;
@property NSUInteger dlnow;

@end

// Multipart boundary: 20 random characters of the base64 alphabet.
static std::string
createBoundary()
{
	const char* table = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	unsigned char random[20];
	char boundary[21];
	if (SecRandomCopyBytes(kSecRandomDefault, sizeof(random), random) != 0) {
		return std::string("qwertyuiop");
	}
	for (int i = 0; i < 20; i++) {
		boundary[i] = table[random[i] & 0x3f];
	}
	boundary[20] = 0;
	return std::string(boundary);
}

class HttpObject
{
public:
	HttpObject() {}
	virtual ~HttpObject() {}

	virtual int perform() = 0;

	void reset()
	{
		m_url.clear();
		m_headers.clear();
		m_isPost   = false;
		m_postData = nil;
		m_boundary.clear();
		m_httpCode = 0;
		m_ctx          = NULL;
		m_progressFunc = NULL;
		m_headerFunc   = NULL;
		m_writeFunc    = NULL;
	}

	void appendHeader(const char* header)
	{
		std::string line(header);
		if (line == "Expect:") {
			return;
		}
		std::string::size_type pos = line.find(':');
		if (pos == std::string::npos) {
			return;
		}
		std::string name(line, 0, pos);
		std::string value(line, pos + 1);
		m_headers.push_back(std::make_pair(name, value));
	}

	void setPostFields()
	{
		m_isPost = true;
	}

	void setPostData(long contentLength, const void* data)
	{
		m_isPost = true;
		m_postData = [[NSMutableData alloc] initWithBytes:data length:contentLength];
	}

	void addFormData(const char* name, long contentLength, const void* data)
	{
		if (!m_postData) {
			m_postData = [[NSMutableData alloc] initWithLength:0];

			m_boundary = createBoundary();
		}
		NSMutableData* body = m_postData;
		appendBoundary(body, @"--%s\r\n", m_boundary);
		[body appendData:[@"Content-Disposition: form-data; name=\"" dataUsingEncoding:NSUTF8StringEncoding]];
		[body appendBytes:name length:strlen(name)];
		[body appendData:[@"\"\r\n\r\n" dataUsingEncoding:NSUTF8StringEncoding]];
		[body appendBytes:data length:contentLength];
		[body appendData:[@"\r\n" dataUsingEncoding:NSUTF8StringEncoding]];
	}

	void setupConnection(const char* url, const char* /*proxy*/, void* callbackContext,
	                     void* progressCallback, void* headerCallback, void* writeCallback)
	{
		m_url          = std::string(url);
		m_ctx          = callbackContext;
		m_progressFunc = progressCallback;
		m_headerFunc   = headerCallback;
		m_writeFunc    = writeCallback;
	}

	long getHttpCode()
	{
		return m_httpCode;
	}

protected:
	static void appendBoundary(NSMutableData* body, NSString* format, const std::string& boundary)
	{
		[body appendData:[[NSString stringWithFormat:format, boundary.c_str()] dataUsingEncoding:NSUTF8StringEncoding]];
	}

	// Builds the request from the collected URL, headers and body, then clears them.
	NSMutableURLRequest* createRequest()
	{
		NSMutableURLRequest* request = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithUTF8String:m_url.c_str()]]
		                                                       cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
		                                                   timeoutInterval:60.0];
		for (int i = 0; i < m_headers.size(); i++) {
			[request setValue:[NSString stringWithUTF8String:m_headers[i].second.c_str()]
			 forHTTPHeaderField:[NSString stringWithUTF8String:m_headers[i].first.c_str()]];
		}
		if (m_isPost) {
			[request setHTTPMethod:@"POST"];
			if (m_postData) {
				if (!m_boundary.empty()) {
					[request setValue:[NSString stringWithFormat:@"multipart/form-data; boundary=%s", m_boundary.c_str()]
					 forHTTPHeaderField:@"Content-Type"];
					appendBoundary(m_postData, @"--%s--\r\n", m_boundary);
				}
				[request setHTTPBody:m_postData];
			}
		}
		m_url.clear();
		m_headers.clear();
		if (m_postData) {
			[m_postData release];
			m_postData = nil;
		}
		return request;
	}

	std::string                                       m_url;
	std::vector<std::pair<std::string, std::string> > m_headers;
	bool                                              m_isPost;
	NSMutableData*                                    m_postData;
	std::string                                       m_boundary;
	void*                                             m_ctx;
	void*                                             m_progressFunc;
	void*                                             m_headerFunc;
	void*                                             m_writeFunc;
	int                                               m_httpCode;
};

// NSURLConnection (before iOS 7)
class HttpObjectC : public HttpObject
{
public:
	HttpObjectC()
	{
		reset();
	}

	virtual ~HttpObjectC()
	{
		if (m_postData) {
			[m_postData release];
		}
	}

	virtual int perform()
	{
		@autoreleasepool {
			ConnectionDataDelegate* delegate = [[[ConnectionDataDelegate alloc] init] autorelease];
			[delegate setCtx:m_ctx];
			[delegate setProgress_func:(HTTP_PROGRESS_FUNC)m_progressFunc];
			[delegate setHeaderReceive_func:(HTTP_RECEIVE_FUNC)m_headerFunc];
			[delegate setWrite_func:(HTTP_RECEIVE_FUNC)m_writeFunc];
			NSMutableURLRequest* request = createRequest();

			dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
			[delegate setFinish:^{
				dispatch_semaphore_signal(semaphore);
			}];
			NSURLConnection* connection = [[[NSURLConnection alloc] initWithRequest:request delegate:delegate] autorelease];
			int result;
			if (!connection) {
				result = -2;
			} else {
				[[NSRunLoop currentRunLoop] runUntilDate:[NSDate distantFuture]];
				dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);
				if ([delegate cancelled]) {
					result = -3;
				} else if ([delegate failed]) {
					result = [delegate error_code];
				} else {
					m_httpCode = [delegate status_code];
					result = 0;
				}
			}
			[delegate setFinish:nil];
			dispatch_release(semaphore);
			return result;
		}
	}
};

// NSURLSession (iOS 7 and later)
class HttpObjectS : public HttpObject
{
public:
	HttpObjectS()
	{
		reset();
		m_delegate = [[SessionDataDelegate alloc] init];
		NSURLSessionConfiguration* config = [NSURLSessionConfiguration defaultSessionConfiguration];
		[config setRequestCachePolicy:NSURLRequestReloadIgnoringLocalCacheData];
		m_queue = [[NSOperationQueue alloc] init];
		[m_queue setMaxConcurrentOperationCount:1];
		m_session = [NSURLSession sessionWithConfiguration:config delegate:m_delegate delegateQueue:m_queue];
	}

	virtual ~HttpObjectS()
	{
		if (m_postData) {
			[m_postData release];
		}
		[m_session invalidateAndCancel];
		[m_queue release];
		[m_delegate release];
	}

	virtual int perform()
	{
		m_delegate.ctx                = m_ctx;
		m_delegate.progress_func      = (HTTP_PROGRESS_FUNC)m_progressFunc;
		m_delegate.headerReceive_func = (HTTP_RECEIVE_FUNC)m_headerFunc;
		m_delegate.write_func         = (HTTP_RECEIVE_FUNC)m_writeFunc;
		m_delegate.cancelled          = NO;
		m_delegate.failed             = NO;
		m_delegate.dltotal            = 0;
		m_delegate.dlnow              = 0;
		NSMutableURLRequest* request = createRequest();

		dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
		m_delegate.finish = ^{
			dispatch_semaphore_signal(semaphore);
		};
		[[m_session dataTaskWithRequest:request] resume];
		dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);
		int result;
		if ([m_delegate cancelled]) {
			result = -3;
		} else if ([m_delegate failed]) {
			result = [m_delegate error_code];
		} else {
			m_httpCode = [m_delegate status_code];
			result = 0;
		}
		[m_delegate setFinish:nil];
		dispatch_release(semaphore);
		return result;
	}

private:
	SessionDataDelegate* m_delegate;
	NSOperationQueue*    m_queue;
	NSURLSession*        m_session;
};

#endif // HttpObject_h
