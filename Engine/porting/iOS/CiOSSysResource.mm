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
//  CiOSSysResource.cpp
//  GameEngine
//
//

#import <UIKit/UIKit.h>
#include <iostream>
#include "CiOSSysResource.h"
#include "CiOSPlatform.h"

CiOSSysResource::~CiOSSysResource() {}

CiOSSysResource&
CiOSSysResource::getInstance()
{
    static CiOSSysResource instance;
    return instance;
}

void
CiOSSysResource::requestDevID()
{
    // 端末IDはキーチェーンに保存しておき、なければUUIDを生成して保存する
    CiOSPlatform& platform = (CiOSPlatform&)CPFInterface::getInstance().platform();
    m_size_devId = platform.getDeviceToken(m_devId, sizeof(m_devId));
    if (!m_size_devId) {
        NSString * uuid = [[NSUUID UUID] UUIDString];
        m_size_devId = [uuid length];
        const char * devId = [uuid UTF8String];
        platform.setDeviceToken(devId);
        strncpy(m_devId, devId, m_size_devId);
    }
    m_devId[m_size_devId] = 0;
    m_devId_received = true;
}

int
CiOSSysResource::getDevID(char * retBuf, int maxlen)
{
    int len = (m_size_devId < maxlen) ? m_size_devId : maxlen - 1;
    strncpy(retBuf, m_devId, len);
    retBuf[len] = 0;
    return strlen(retBuf);
}
