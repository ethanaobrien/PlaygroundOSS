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
#include "CKLBScrMgrDefault.h"
#include "CKLBScrMgrSlide.h"

static CKLBScrMgrSurfFactory factorySurf("slide");
static CKLBScrMgrDefaultFactory factory("default");

CKLBScrMgrSurfFactory::CKLBScrMgrSurfFactory(const char * name)
: IMgrEntry(name)
{
}

CKLBScrMgrSurfFactory::~CKLBScrMgrSurfFactory()
{
}

CKLBScrollMgr *
CKLBScrMgrSurfFactory::createManager(int argc, int args[])
{
	float brake       = (argc > 0) ? (float)args[0] : (float)DEFAULT_BRAKE;
	float speedFactor = (argc > 1) ? (float)args[1] : (float)DEFAULT_SPEEDFACTOR;
	return KLBNEWC(CKLBScrMgrSurf, (brake / 1000.0f, speedFactor / 1000.0f));
}

CKLBScrollMgr *
CKLBScrMgrSurfFactory::createManagerByProperty(CKLBPropertyBag * pProp)
{
	float brake = (pProp->getIndex("brake") >= 0)
		? (float)pProp->getPropertyInt("brake")
		: (float)DEFAULT_BRAKE;
	float speedFactor = (pProp->getIndex("speedfactor") >= 0)
		? (float)pProp->getPropertyInt("speedfactor")
		: (float)DEFAULT_SPEEDFACTOR;
	return KLBNEWC(CKLBScrMgrSurf, (brake / 1000.0f, speedFactor / 1000.0f));
}

CKLBScrMgrSurf::CKLBScrMgrSurf(float brake, float speedFactor)
: m_brake               (brake)
, m_velocity            (0.0f)
, m_speedFactor         (speedFactor)
, m_position            (0.0f)
, m_targetPosition      (0.0f)
, m_accumulatedPosition (0.0f)
, m_scrollEnabled       (false)
, m_dragging            (true)
, m_callbackPending     (false)
{
}

CKLBScrMgrSurf::~CKLBScrMgrSurf()
{
}

void
CKLBScrMgrSurf::setMargin(int /* top */, int /* bottom */)
{
}

void
CKLBScrMgrSurf::setScrollEnable(bool enable)
{
	m_scrollEnabled = enable;
}

void
CKLBScrMgrSurf::setScrollPhysicsInit(int position)
{
	m_dragging             = false;
	m_dragStartPosition    = position;
	m_previousDragPosition = (float)position;
	m_velocity             = 0.0f;
	m_dragDelta            = 0.0f;
}

void
CKLBScrMgrSurf::setScrollPhysicsTarget(int position)
{
	float currentPosition = (float)position;
	m_dragDelta = currentPosition - m_previousDragPosition;
	if(m_dragging) {
		setScrollPhysicsInit(position);
	}
	m_previousDragPosition = currentPosition;

	m_accumulatedPosition -= m_dragDelta;
	m_accumulatedPosition += m_velocity;
	m_velocity *= m_brake;

	float displayPosition = m_accumulatedPosition;
	if(m_lenLoop > 0) {
		displayPosition = loopRound(displayPosition);
	} else if(displayPosition < 0.0f) {
		m_velocity = 0.0f;
		displayPosition = 0.0f;
	} else if(displayPosition > (float)m_maxPos) {
		m_velocity = 0.0f;
		displayPosition = (float)m_maxPos;
	}
	m_position = displayPosition;
	m_targetPosition = displayPosition;
	m_accumulatedPosition = displayPosition;
	m_callbackPending = true;
}

void
CKLBScrMgrSurf::updatePosition()
{
	m_accumulatedPosition += m_velocity;
	m_velocity *= m_brake;

	float position = m_accumulatedPosition;
	if(m_lenLoop > 0) {
		position = loopRound(position);
	} else if(position < 0.0f) {
		m_velocity = 0.0f;
		position = 0.0f;
	} else if(position > (float)m_maxPos) {
		m_velocity = 0.0f;
		position = (float)m_maxPos;
	}
	m_position = position;
}

void
CKLBScrMgrSurf::onScrollDragEnd(int /* position */)
{
	m_dragging = true;
	if(fabsf(m_dragDelta) < 4.0f) {
		m_dragDelta = 0.0f;
		m_velocity = 0.0f;
	}
	m_velocity -= m_dragDelta * m_speedFactor;
}

void
CKLBScrMgrSurf::setInitial(int position)
{
	setPosition(position, 0);
	m_accumulatedPosition = m_targetPosition;
	m_position = loopRound(m_targetPosition);
	m_velocity = 0.0f;
	m_precallPos = (int)m_position;
}

void
CKLBScrMgrSurf::setPosition(int position, int direction)
{
	if(m_scrollEnabled) {
		m_accumulatedPosition = m_targetPosition;
	} else {
		m_targetPosition = (float)position;
		if(m_lenLoop == 0) {
			if((direction == 1 && m_position >= (float)m_maxPos)
			|| (direction == -1 && m_position <= 0.0f)) {
				m_velocity = 0.0f;
			}
		}
		if(fabsf(m_velocity) < 3.0f) {
			m_velocity = 0.0f;
		}
		m_accumulatedPosition = m_targetPosition;
	}
	m_position = loopRound(m_targetPosition);
}

int
CKLBScrMgrSurf::getPosition()
{
	return (int)m_position;
}

int
CKLBScrMgrSurf::getBarPosition()
{
	return (int)m_position;
}

void
CKLBScrMgrSurf::execute(u32 /* deltaT */)
{
	if(fabsf(m_velocity) < 0.5f) {
		m_velocity = 0.0f;
		execCallback((int)m_position);
		m_callbackPending = false;
		return;
	}

	m_accumulatedPosition += m_velocity;
	m_velocity             *= m_brake;

	float position = m_accumulatedPosition;
	if(m_lenLoop > 0) {
		position = loopRound(position);
	} else {
		if(position < 0.0f) {
			m_velocity = 0.0f;
			position = 0.0f;
		} else if(position > (float)m_maxPos) {
			m_velocity = 0.0f;
			position = (float)m_maxPos;
		}
	}
	m_position = position;
}

bool
CKLBScrMgrSurf::stillScrolling()
{
	return fabsf(m_velocity) > 0.5f;
}

CKLBScrMgrDefaultFactory::CKLBScrMgrDefaultFactory(const char * name) 
: IMgrEntry (name) 
{
}

CKLBScrMgrDefaultFactory::~CKLBScrMgrDefaultFactory() 
{
}

CKLBScrollMgr *
CKLBScrMgrDefaultFactory::createManager(int argc, int args[])
{
	int delay = (argc > 0) ? args[0] : DEFAULT_DELAY;
	return KLBNEWC(CKLBScrMgrDefault, (delay));
}

CKLBScrollMgr *
CKLBScrMgrDefaultFactory::createManagerByProperty(CKLBPropertyBag * pProp)
{
	int delay = (pProp->getIndex("delay") >= 0) ? pProp->getPropertyInt("delay") : DEFAULT_DELAY;
	return KLBNEWC(CKLBScrMgrDefault, (delay));
}


/*
  サンプルのスクロールマネージャ実装。
  与えられた位置を即その場で反映し、バーの位置 = 値の位置という極めて基本的なサンプル。
  */

CKLBScrMgrDefault::CKLBScrMgrDefault(int delay) 
: m_posTarget   (0.0f)
, m_posNow      (0.0f)
, m_delay       (delay)
, m_mvDir       (0)
, m_speed       (0.0f) 
{
}

CKLBScrMgrDefault::~CKLBScrMgrDefault() 
{
}

void
CKLBScrMgrDefault::setMargin(int /*top*/, int /*bottom*/) {}

void
CKLBScrMgrDefault::setInitial(int pos)
{
	setPosition(pos, 0);
	m_posNow = m_posTarget;
}

void
CKLBScrMgrDefault::setPosition(int pos, int dir)
{
	m_posTarget = loopRound((float)pos);
	m_mvDir = dir;	// 移動方向
}

int
CKLBScrMgrDefault::getPosition()
{
	return (int)m_posNow;
}

int
CKLBScrMgrDefault::getBarPosition()
{
	return (int)m_posTarget;
}

void
CKLBScrMgrDefault::execute(u32 /* deltaT */)
{
	if(   (int)m_posTarget == (int)(m_posNow + 0.05f)
	   || (m_speed != 0.0f && fabs(m_speed) <= 0.2f)) {
		m_posNow    = m_posTarget;
		m_mvDir     = 0;
		m_speed     = 0.0f;
		execCallback(m_posNow);
		return;
	}
	float target = m_posTarget;
	if(m_lenLoop) {
		int distance = (int)fabs(m_posNow - target);
		if(distance >= abs(m_lenLoop - distance)) {
			if(target < m_posNow) {
				target += m_lenLoop;
			} else {
				target -= m_lenLoop;
			}
		}
	}
	float left = target - m_posNow;

	m_speed   = left / m_delay;
	m_posNow += m_speed;
	m_posNow  = loopRound(m_posNow);
}

bool 
CKLBScrMgrDefault::stillScrolling() {
	return false;
}
