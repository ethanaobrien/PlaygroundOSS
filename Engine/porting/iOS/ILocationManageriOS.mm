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

#import <UIKit/UIKit.h>
#import <CoreLocation/CoreLocation.h>
#include "CKLBLocationManager.h"

@interface LocationManagerImplement : NSObject <CLLocationManagerDelegate>

@property (nonatomic, retain) CLLocationManager* locMgr;
@property (nonatomic) BOOL shouldCallbackLuaOnPermission;

+ (LocationManagerImplement*)sharedLocationManager;
- (void)getLocation;
- (int)getPermissionStatus;
- (void)requirePermission;

@end

@implementation LocationManagerImplement

+ (LocationManagerImplement*)sharedLocationManager
{
	static LocationManagerImplement* sharedInstance = nil;
	static dispatch_once_t onceToken;
	dispatch_once(&onceToken, ^{
		sharedInstance = [[LocationManagerImplement alloc] init];
	});
	return sharedInstance;
}

- (id)init
{
	self = [super init];
	if(_locMgr == nil) {
		_locMgr = [[CLLocationManager alloc] init];
		[_locMgr setDelegate:self];
	}
	_shouldCallbackLuaOnPermission = NO;
	return self;
}

- (void)getLocation
{
	if([[[UIDevice currentDevice] systemVersion] floatValue] >= 8.0f) {
		CLAuthorizationStatus status = [CLLocationManager authorizationStatus];
		if(status == kCLAuthorizationStatusAuthorizedAlways || status == kCLAuthorizationStatusAuthorizedWhenInUse) {
			[_locMgr startUpdatingLocation];
		} else {
			ILocationManager::getInstance()->notifyLocation(1, 1, -1.0, -1.0, "Failed to get Authorization");
		}
	} else {
		[_locMgr startUpdatingLocation];
	}
}

- (int)getPermissionStatus
{
	CLAuthorizationStatus status = [CLLocationManager authorizationStatus];
	if(status == kCLAuthorizationStatusAuthorizedAlways || status == kCLAuthorizationStatusAuthorizedWhenInUse) {
		return 1;
	}
	if(status == kCLAuthorizationStatusDenied) {
		return 2;
	}
	return 0;
}

- (void)requirePermission
{
	ILocationManager* manager = ILocationManager::getInstance();
	if([[[UIDevice currentDevice] systemVersion] floatValue] >= 8.0f) {
		CLAuthorizationStatus status = [CLLocationManager authorizationStatus];
		if(status == kCLAuthorizationStatusNotDetermined) {
			_shouldCallbackLuaOnPermission = YES;
			[_locMgr requestWhenInUseAuthorization];
		} else if(status == kCLAuthorizationStatusAuthorizedAlways || status == kCLAuthorizationStatusAuthorizedWhenInUse) {
			manager->notifyLocation(2, 0, -1.0, -1.0, "Permission gained");
		} else {
			int reason = (status == kCLAuthorizationStatusDenied) ? 1 : 3;
			manager->notifyLocation(1, reason, -1.0, -1.0, "Failed to get Authorization");
		}
	} else {
		manager->notifyLocation(2, 0, -1.0, -1.0, "Permission gained");
	}
}

- (void)locationManager:(CLLocationManager *)manager didChangeAuthorizationStatus:(CLAuthorizationStatus)status
{
	if(_shouldCallbackLuaOnPermission) {
		_shouldCallbackLuaOnPermission = NO;
		if(status != kCLAuthorizationStatusNotDetermined) {
			if(status == kCLAuthorizationStatusAuthorizedAlways || status == kCLAuthorizationStatusAuthorizedWhenInUse) {
				ILocationManager::getInstance()->notifyLocation(2, 0, -1.0, -1.0, "Permission gained");
			} else {
				int reason = (status == kCLAuthorizationStatusDenied) ? 1 : 3;
				ILocationManager::getInstance()->notifyLocation(1, reason, -1.0, -1.0, "Failed to get Authorization");
			}
		}
	}
}

- (void)locationManager:(CLLocationManager *)manager didUpdateLocations:(NSArray *)locations
{
	CLLocation* location = [locations lastObject];
	double latitude = location.coordinate.latitude;
	double longitude = location.coordinate.longitude;
	ILocationManager::getInstance()->notifyLocation(0, 0, latitude, longitude, "Succeeded");
}

- (void)locationManager:(CLLocationManager *)manager didFailWithError:(NSError *)error
{
	ILocationManager::getInstance()->notifyLocation(1, 2, -1.0, -1.0, "Failed to get location");
}

@end

class ILocationManageriOS : public ILocationManager
{
public:
	explicit ILocationManageriOS(CKLBLocationManager* owner)
	: ILocationManager(owner)
	{
		s_locationManager = [LocationManagerImplement sharedLocationManager];
		m_isLocating = false;
	}
	virtual ~ILocationManageriOS();
	virtual void requireLocation();
	virtual bool stopLocation();
	virtual int getPermissionStatus();
	virtual void requirePermission();
private:
	static LocationManagerImplement* s_locationManager;
	bool m_isLocating;
};

LocationManagerImplement* ILocationManageriOS::s_locationManager = nil;

ILocationManageriOS::~ILocationManageriOS()
{
	s_locationManager = nil;
}

ILocationManager*
ILocationManager::create(CKLBLocationManager* owner)
{
	klb_assertNull(!s_instance, "Only one LocationManager is allowed !");
	s_instance = KLBNEWC(ILocationManageriOS, (owner));
	return s_instance;
}

bool
ILocationManageriOS::stopLocation()
{
	[[s_locationManager locMgr] stopUpdatingLocation];
	m_isLocating = false;
	return true;
}

void
ILocationManageriOS::requireLocation()
{
	if(!m_isLocating) {
		m_isLocating = true;
		[s_locationManager getLocation];
	}
}

int
ILocationManageriOS::getPermissionStatus()
{
	return [s_locationManager getPermissionStatus];
}

void
ILocationManageriOS::requirePermission()
{
	[s_locationManager requirePermission];
}
