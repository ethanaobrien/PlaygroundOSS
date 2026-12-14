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
#import <Foundation/Foundation.h>
#include "AdManager.h"
#import "FirebaseExtension.h"

class IAdManageriOS : public IAdManager
{
public:
	explicit IAdManageriOS(CKLBAdManager* owner) : IAdManager(owner) {}
	virtual ~IAdManageriOS();
	virtual void preloadAd(bool npa, const char* placement);
	virtual void showAd();
};

extern IAdManager* g_adManager;

IAdManageriOS::~IAdManageriOS()
{
}

IAdManager*
IAdManager::getInstance(CKLBAdManager* owner)
{
	klb_assertNull(!g_adManager, "Only one LocationManager is allowed !");
	g_adManager = new IAdManageriOS(owner);
	return g_adManager;
}

void
IAdManageriOS::preloadAd(bool npa, const char* placement)
{
	NSLog(@"TEST_ADMOB : npaFlg = %s", npa ? "TRUE" : "FALSE");
	[[FirebaseExtension sharedInstance] PreloadRewardedAd:npa :placement];
}

void
IAdManageriOS::showAd()
{
	[[FirebaseExtension sharedInstance] ShowRewardedAd];
}
