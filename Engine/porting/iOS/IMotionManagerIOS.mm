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

#import <CoreMotion/CoreMotion.h>
#include "CKLBMotionManager.h"

class IMotionManagerIOS : public IMotionManager
{
public:
	IMotionManagerIOS();
	virtual ~IMotionManagerIOS();
	virtual void start();
	virtual void stop();
	virtual float getAzimuth();
	virtual float getElevation();
private:
	CMMotionManager*	m_motionManager;
	float				m_azimuth;
	float				m_elevation;
};

IMotionManager*
IMotionManager::getInstance()
{
	if(!s_instance) {
		s_instance = new IMotionManagerIOS();
	}
	return s_instance;
}

IMotionManagerIOS::IMotionManagerIOS()
: m_motionManager	(nil)
, m_azimuth			(0.0f)
, m_elevation		(0.0f)
{
	m_motionManager = [[CMMotionManager alloc] init];
}

void
IMotionManagerIOS::start()
{
	if(m_motionManager && [m_motionManager isGyroAvailable]) {
		m_motionManager.gyroUpdateInterval = 0.01;
		[m_motionManager startDeviceMotionUpdatesToQueue:[NSOperationQueue currentQueue]
											 withHandler:^(CMDeviceMotion *motion, NSError *error) {
			m_azimuth	= motion.attitude.pitch;
			m_elevation	= motion.attitude.roll;
		}];
	}
}

void
IMotionManagerIOS::stop()
{
	if(m_motionManager && [m_motionManager isGyroAvailable]) {
		[m_motionManager stopDeviceMotionUpdates];
	}
}

float
IMotionManagerIOS::getAzimuth()
{
	return m_azimuth;
}

float
IMotionManagerIOS::getElevation()
{
	return m_elevation;
}

IMotionManagerIOS::~IMotionManagerIOS()
{
}
