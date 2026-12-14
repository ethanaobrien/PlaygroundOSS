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
#ifndef KLBPlaygroundExtension_h
#define KLBPlaygroundExtension_h

#include <jni.h>

// Base of the Java-backed platform extensions (Backtrace, movie playback).
// The shipped typeinfo name is "32KLBPlaygroundExtension_Extension": a
// top-level class, not a namespace member.
class KLBPlaygroundExtension_Extension
{
public:
	virtual void onPause() {}
	virtual void onResume() {}
	virtual void registerPlatformCallbacks() {}

protected:
	jclass m_javaClass;
};

#endif // KLBPlaygroundExtension_h
