//
//  CAXException.h
//
//  The exception of Apple's Core Audio utility classes (PublicUtility),
//  reduced to what the audio controller uses: an operation name and the
//  OSStatus it failed with.
//

#ifndef CAXException_h
#define CAXException_h

#include <MacTypes.h>
#include <string.h>

class CAXException {
public:
	CAXException(const char *operation, OSStatus err) :
		mError(err)
	{
		if (operation == NULL)
			mOperation[0] = '\0';
		else if (strlen(operation) >= sizeof(mOperation)) {
			memcpy(mOperation, operation, sizeof(mOperation) - 1);
			mOperation[sizeof(mOperation) - 1] = '\0';
		} else
			strlcpy(mOperation, operation, sizeof(mOperation));
	}

	char			mOperation[256];
	const OSStatus	mError;
};

#define XThrowIfError(error, operation)						\
	do {													\
		OSStatus __err = error;								\
		if (__err) {										\
			throw CAXException(operation, __err);			\
		}													\
	} while (0)

#endif
