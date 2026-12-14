#include "RenderingFramework.h"

CImageBuffer::CImageBuffer()
:next				(NULL)
,refCounter			(0)
,buffer				(0)
{
}

CImageBuffer::~CImageBuffer() {
}

void CImageBuffer::incrementRefCount() {
	refCounter++;
}

void CImageBuffer::decrementRefCount() {
	if (refCounter > 0) {
		refCounter--;
	} else {
		klb_assertAlways("Reference counting error");
	}
}
