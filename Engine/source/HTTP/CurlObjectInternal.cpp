#include "MultithreadedNetwork.h"

CurlObjectInternal*
CurlObjectInternal::create()
{
	CURL* curl = curl_easy_init();
	return curl ? new CurlObjectInternal(curl) : NULL;
}

void
CurlObjectInternal::destroy(CurlObjectInternal* operation)
{
	delete operation;
}

bool
CurlObjectInternal::initializeLibrary()
{
	return curl_global_init(CURL_GLOBAL_ALL) == CURLE_OK;
}

void
CurlObjectInternal::shutdownLibrary()
{
	curl_global_cleanup();
}

void
CurlObjectInternal::reset()
{
	freeFormHeaders();
	m_formEnd = NULL;
	m_postConfigured = false;
}

void
CurlObjectInternal::cleanup()
{
	curl_easy_cleanup(m_curl);
}

int
CurlObjectInternal::perform()
{
	return curl_easy_perform(m_curl);
}

void
CurlObjectInternal::freeFormHeaders()
{
	if (m_form) {
		curl_formfree(m_form);
		m_form = NULL;
	}
	if (m_headers) {
		curl_slist_free_all(m_headers);
		m_headers = NULL;
	}
}

void
CurlObjectInternal::appendHeader(const char* header)
{
	m_headers = curl_slist_append(m_headers, header);
}

void
CurlObjectInternal::setPostFields()
{
	curl_easy_setopt(m_curl, CURLOPT_HTTPPOST, m_form);
	m_postConfigured = true;
}

void
CurlObjectInternal::setPostData(long contentLength, const void* data)
{
	curl_easy_setopt(m_curl, CURLOPT_POSTFIELDSIZE, contentLength);
	curl_easy_setopt(m_curl, CURLOPT_COPYPOSTFIELDS, data);
	m_postConfigured = true;
}

void
CurlObjectInternal::addFormData(const char* name, long contentLength, const void* data)
{
	curl_formadd(&m_form, &m_formEnd,
	             CURLFORM_COPYNAME, name,
	             CURLFORM_CONTENTSLENGTH, contentLength,
	             CURLFORM_COPYCONTENTS, data,
	             CURLFORM_END);
}

void
CurlObjectInternal::setupConnection(const char* url, const char* proxy, void* callbackContext,
	                           void* progressCallback, void* headerCallback, void* writeCallback)
{
	curl_easy_setopt(m_curl, CURLOPT_HTTPHEADER, m_headers);
	if (!m_postConfigured) {
		curl_easy_setopt(m_curl, CURLOPT_HTTPGET, 1L);
	}
	curl_easy_setopt(m_curl, CURLOPT_URL, url);
	curl_easy_setopt(m_curl, CURLOPT_PROXY, proxy);
	curl_easy_setopt(m_curl, CURLOPT_NOPROGRESS, 0L);
	curl_easy_setopt(m_curl, CURLOPT_NOSIGNAL, 1L);
	curl_easy_setopt(m_curl, CURLOPT_PROGRESSDATA, callbackContext);
	curl_easy_setopt(m_curl, CURLOPT_PROGRESSFUNCTION, progressCallback);
	curl_easy_setopt(m_curl, CURLOPT_HEADERDATA, callbackContext);
	curl_easy_setopt(m_curl, CURLOPT_HEADERFUNCTION, headerCallback);
	curl_easy_setopt(m_curl, CURLOPT_WRITEDATA, callbackContext);
	curl_easy_setopt(m_curl, CURLOPT_WRITEFUNCTION, writeCallback);
	curl_easy_setopt(m_curl, CURLOPT_ACCEPT_ENCODING, "gzip,deflate");
}

long
CurlObjectInternal::getHttpCode()
{
	long httpCode;
	curl_easy_getinfo(m_curl, CURLINFO_RESPONSE_CODE, &httpCode);
	return httpCode;
}
