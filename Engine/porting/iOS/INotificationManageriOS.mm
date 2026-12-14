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
#import <UserNotifications/UserNotifications.h>
#include "NotificationManager.h"
#include "INotificationManageriOS.h"
#include "CiOSPlatform.h"

class INotificationManageriOS : public INotificationManager
{
public:
	explicit INotificationManageriOS(CKLBNotificationManager* owner)
	: INotificationManager(owner)
	{
		m_systemVersion = [[[UIDevice currentDevice] systemVersion] floatValue];
	}
	virtual ~INotificationManageriOS();
	virtual void setLocalNotificationWithAlarm(const char* tag, int tagIndex,
		const char* message, int identifier, const char* sound);
	virtual void cancelLocalNotification(const char* tag, int tagIndex);
	virtual void requestPermission();
	virtual bool getEnableNotification();
	virtual void getRemoteToken(char* buffer, int bufferLength);
	virtual void onActivityResume();
private:
	float m_systemVersion;
};

INotificationManager*
INotificationManager::create(CKLBNotificationManager* owner)
{
	klb_assertNull(!s_instance, "Only one NotificationManager is allowed");
	s_instance = KLBNEWC(INotificationManageriOS, (owner));
	return s_instance;
}

void
retryPushNotification(UNNotificationContent* content)
{
	NSDictionary* userInfo = content.userInfo;
	if([[[UIDevice currentDevice] systemVersion] floatValue] < 10.0f) {
		return;
	}
	int retryInterval = [[userInfo objectForKey:@"retryInterval"] integerValue];
	if(retryInterval <= 0) {
		return;
	}
	int retryCounter = [[userInfo objectForKey:@"retryCounter"] integerValue];
	if(retryCounter <= 0) {
		return;
	}
	NSMutableDictionary* newUserInfo = [NSMutableDictionary dictionaryWithDictionary:userInfo];
	[newUserInfo setObject:[NSNumber numberWithInt:retryCounter - 1] forKey:@"retryCounter"];

	NSString* identifier = [NSString stringWithUTF8String:"PushNotification"];
	UNUserNotificationCenter* center = [UNUserNotificationCenter currentNotificationCenter];
	[center removePendingNotificationRequestsWithIdentifiers:@[identifier]];

	UNMutableNotificationContent* newContent = [[UNMutableNotificationContent alloc] init];
	newContent.title		= content.title;
	newContent.body			= content.body;
	newContent.sound		= content.sound;
	newContent.attachments	= content.attachments;
	newContent.userInfo		= newUserInfo;
	UNTimeIntervalNotificationTrigger* trigger = [UNTimeIntervalNotificationTrigger triggerWithTimeInterval:retryInterval repeats:NO];
	UNNotificationRequest* request = [UNNotificationRequest requestWithIdentifier:identifier content:newContent trigger:trigger];
	[center addNotificationRequest:request withCompletionHandler:^(NSError* error) {
	}];
}

void
INotificationManageriOS::setLocalNotificationWithAlarm(const char* tag,
	int tagIndex, const char* message, int identifier, const char* sound)
{
	NSString* tagString = [[[NSString alloc] initWithUTF8String:tag] autorelease];
	if(m_systemVersion < 10.0f) {
		UIApplication* application = [UIApplication sharedApplication];
		NSArray* notifications = [[NSArray alloc] initWithArray:[application scheduledLocalNotifications]];
		for(UILocalNotification* notification in notifications) {
			if([[[notification userInfo] objectForKey:@"tag"] isEqualToString:tagString]) {
				[application cancelLocalNotification:notification];
				break;
			}
		}
		UILocalNotification* notification = [[[UILocalNotification alloc] init] autorelease];
		notification.fireDate		= [[NSDate date] dateByAddingTimeInterval:identifier];
		notification.repeatInterval	= 0;
		notification.alertBody		= [NSString stringWithCString:message encoding:NSUTF8StringEncoding];
		notification.alertAction	= @"Open";
		notification.soundName		= UILocalNotificationDefaultSoundName;
		notification.userInfo		= [NSDictionary dictionaryWithObject:tagString forKey:@"tag"];
		[[UIApplication sharedApplication] scheduleLocalNotification:notification];
	} else {
		UNUserNotificationCenter* center = [UNUserNotificationCenter currentNotificationCenter];
		[center removePendingNotificationRequestsWithIdentifiers:@[tagString]];

		UNMutableNotificationContent* content = [[UNMutableNotificationContent alloc] init];
		content.title	= [[[NSBundle mainBundle] infoDictionary] objectForKey:@"CFBundleDisplayName"];
		content.body	= [[NSString alloc] initWithUTF8String:message];
		content.sound	= [UNNotificationSound defaultSound];
		UNTimeIntervalNotificationTrigger* trigger = [UNTimeIntervalNotificationTrigger triggerWithTimeInterval:identifier repeats:NO];
		UNNotificationRequest* request = [UNNotificationRequest requestWithIdentifier:tagString content:content trigger:trigger];
		[center addNotificationRequest:request withCompletionHandler:^(NSError* error) {
			if(error) {
				notify(1, 2, "Failed to fire a notification");
			}
		}];
	}
}

void
INotificationManageriOS::requestPermission()
{
	if(m_systemVersion < 10.0f) {
		UIUserNotificationSettings* settings = [UIUserNotificationSettings settingsForTypes:(UIUserNotificationTypeSound | UIUserNotificationTypeAlert) categories:nil];
		[[UIApplication sharedApplication] registerUserNotificationSettings:settings];
	} else {
		UNUserNotificationCenter* center = [UNUserNotificationCenter currentNotificationCenter];
		[center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings* settings) {
			if(settings.authorizationStatus == UNAuthorizationStatusNotDetermined) {
				[center requestAuthorizationWithOptions:(UNAuthorizationOptionSound | UNAuthorizationOptionAlert)
									  completionHandler:^(BOOL granted, NSError* error) {
					if(granted) {
						dispatch_async(dispatch_get_main_queue(), ^{
							notify(0, 0, "permission granted");
						});
					} else {
						notify(1, 1, "Failed to get permission");
					}
				}];
			}
		}];
	}
}

void
INotificationManageriOS::cancelLocalNotification(const char* tag, int tagIndex)
{
	NSString* tagString = [[[NSString alloc] initWithUTF8String:tag] autorelease];
	if(m_systemVersion < 10.0f) {
		UIApplication* application = [UIApplication sharedApplication];
		NSArray* notifications = [[NSArray alloc] initWithArray:[application scheduledLocalNotifications]];
		for(UILocalNotification* notification in notifications) {
			if([[[notification userInfo] objectForKey:@"tag"] isEqualToString:tagString]) {
				[application cancelLocalNotification:notification];
				break;
			}
		}
	} else {
		UNUserNotificationCenter* center = [UNUserNotificationCenter currentNotificationCenter];
		[center removePendingNotificationRequestsWithIdentifiers:@[tagString]];
	}
}

bool
INotificationManageriOS::getEnableNotification()
{
	return [[[UIApplication sharedApplication] currentUserNotificationSettings] types] != UIUserNotificationTypeNone;
}

void
INotificationManageriOS::onActivityResume()
{
	notify(2, 0, "");
}

void
INotificationManageriOS::getRemoteToken(char* buffer, int bufferLength)
{
	((CiOSPlatform&)CPFInterface::getInstance().platform()).getRemoteToken(buffer, bufferLength);
}

INotificationManageriOS::~INotificationManageriOS()
{
}
