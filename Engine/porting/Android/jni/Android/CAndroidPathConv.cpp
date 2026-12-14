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
#include <string.h>
#include "CJNI.h"
#include "CAndroidPathConv.h"
#include "PackageDefine.h"

// Placeholder name: the shipped unit has an unreferenced empty function here.
void CAndroidPathConv_emptyPlaceholder() {}

void
CKLBPathConv::create_external()
{
    // Java 側で生成した、file://external に相当するpathを初回のみ取得し、以後保持する。
	jclass cls_pfif = CJNI::getJNIEnv()->FindClass(JNI_LOAD_PATH);
	jfieldID id_external = CJNI::getJNIEnv()->GetStaticFieldID(cls_pfif, "m_path_external", "Ljava/lang/String;");
	jstring obj_external = (jstring)CJNI::getJNIEnv()->GetStaticObjectField(cls_pfif, id_external);
	const char* str1 = CJNI::getJNIEnv()->GetStringUTFChars(obj_external, 0);
	char * buf = new char [ strlen(str1) + 1 ];
	strcpy(buf, str1);
	m_external = (const char *)buf;

	CJNI::getJNIEnv()->DeleteLocalRef(cls_pfif);
	//CJNI::getJNIEnv()->DeleteLocalRef(id_external);
	CJNI::getJNIEnv()->DeleteLocalRef(obj_external);
}

void
CKLBPathConv::create_install()
{
    // Java 側で生成した、file://install に相当するpathを初回のみ取得し、以後保持する。
	jclass cls_pfif = CJNI::getJNIEnv()->FindClass(JNI_LOAD_PATH);
	jfieldID id_install = CJNI::getJNIEnv()->GetStaticFieldID(cls_pfif, "m_path_install", "Ljava/lang/String;");
	jstring obj_install = (jstring)CJNI::getJNIEnv()->GetStaticObjectField(cls_pfif, id_install);
	const char* str1 = CJNI::getJNIEnv()->GetStringUTFChars(obj_install, 0);
	char * buf = new char [ strlen(str1) + 1 ];
	strcpy(buf, str1);
	m_install = (const char *)buf;

	CJNI::getJNIEnv()->DeleteLocalRef(cls_pfif);
	//CJNI::getJNIEnv()->DeleteLocalRef(id_install);
	CJNI::getJNIEnv()->DeleteLocalRef(obj_install);
}
