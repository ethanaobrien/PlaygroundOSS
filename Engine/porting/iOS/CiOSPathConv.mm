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
//  iOSPathConv.cpp
//
//
#include <sys/stat.h>
#include <errno.h>
#include "CAndroidPathConv.h"
#include "CPFInterface.h"

void
CKLBPathConv::create_external()
{
    // file://external を作る
    NSString * nshome = NSHomeDirectory();
    const char * home = [nshome UTF8String];
    size_t length = strlen(home) + strlen(PATH_EXTERN);
    char * buf = new char [length + 1];
    strcpy(buf, home);
    strcat(buf, PATH_EXTERN);
    m_external = (const char *)buf;
    if (mkdir(m_external, 0755) == 0)
    {
        CPFInterface::getInstance().platform().excludePathFromBackup(m_external);
    }
}

void
CKLBPathConv::create_install()
{
    // file://install を作る
    NSString * nshome = [[NSBundle mainBundle] bundlePath];
    const char * home = [nshome UTF8String];
    size_t length = strlen(home) + strlen(PATH_INSTALL);
    char * buf = new char [length + 1];
    strcpy(buf, home);
    strcat(buf, PATH_INSTALL);
    m_install = (const char *)buf;
}
