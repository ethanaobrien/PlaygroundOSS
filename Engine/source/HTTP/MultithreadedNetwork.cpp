#include "MultithreadedNetwork.h"

NetworkManager NetworkManager::s_manager;

NetworkManager::NetworkManager()
	: m_bStarted(false)
{
}

NetworkManager::~NetworkManager()
{
}

// TODO : Task destruction will have task executed at a given frame
// and all task are killed AT THE END OF FRAME.
// Make sure that we kill the network manager AFTER that.

/*static*/
bool 
NetworkManager::startNetworkManager() 
{
	s_manager.m_bPaused = false;
	if(s_manager.m_bStarted) {
		if(s_manager.m_eventLock) {
			WAKE_THREAD(s_manager.m_eventLock);
		}
	} else {
		// 1. Start Thread
		s_manager.m_lock 				= ALLOC_LOCK();
		s_manager.m_eventLock			= ALLOCEVENT_LOCK();
		s_manager.m_bShutDownComplete	= false;
		s_manager.m_thread				= NULL;
		s_manager.m_bShutDown			= false;

		s_manager.m_thread = CREATE_THREAD(threadFunc,&s_manager);
		s_manager.m_bStarted = true;
	}
	return s_manager.m_thread != 0;
}

/*static*/
void 
NetworkManager::stopNetworkManager(bool complete) 
{
	if (!complete) {
		s_manager.m_bPaused = true;
		releaseAllConnections();
		return;
	}

	s_manager.m_bShutDown = true;
	releaseAllConnections();
	
	// May be asleep
	if(s_manager.m_eventLock) {
		WAKE_THREAD(s_manager.m_eventLock);
		while (s_manager.m_bShutDownComplete == false) {
			// Wait other thread complete loop.
		}
	}

	// TODO clear all entries.
	klb_assertNull(s_manager.m_entries.empty(), "Remaining connection !?");

	if(s_manager.m_thread) {
		FREE_THREAD(s_manager.m_thread);
		s_manager.m_thread = NULL;
	}
	if(s_manager.m_lock) {
		FREE_LOCK(s_manager.m_lock);
		s_manager.m_lock = NULL;
	}
	if(s_manager.m_eventLock) {
		FREEEVENT_LOCK(s_manager.m_eventLock);
		s_manager.m_eventLock = NULL;
	}
}

void
NetworkManager::releaseAllConnections()
{
	LOCK(s_manager.m_lock);
	for(std::list<CKLBHTTPInterface*>::iterator it = s_manager.m_entries.begin(); it != s_manager.m_entries.end(); ++it) {
		(*it)->stop();
		s_manager.m_killEntries.push_back(*it);
	}
	s_manager.m_entries.clear();
	UNLOCK(s_manager.m_lock);
}

/*static*/
CKLBHTTPInterface* 
NetworkManager::createConnection() 
{
	CKLBHTTPInterface* connection = KLBNEW(CKLBHTTPInterface);
	if (connection) {
		LOCK(s_manager.m_lock);
		s_manager.m_entries.push_back(connection);
		UNLOCK(s_manager.m_lock);
	}
	return connection;
}

/*static*/
void
NetworkManager::wakeUp()
{
	WAKE_THREAD(s_manager.m_eventLock);
}












/*static*/
void 
NetworkManager::releaseConnection(CKLBHTTPInterface* connection) 
{
	if (!connection) { return; }

	LOCK(s_manager.m_lock);
	s32 expectedCount = s_manager.m_entries.size();
	expectedCount--;
	connection->stop();
	s_manager.m_entries.remove(connection);
	s_manager.m_killEntries.push_back(connection);
	klb_assert(s_manager.m_entries.size() == expectedCount, "Error");
	UNLOCK(s_manager.m_lock);
	
	// May be asleep
	WAKE_THREAD(s_manager.m_eventLock);
}

/*static*/ 
s32 
NetworkManager::threadFunc(void* /*pThread*/, void* data) 
{
	return ((NetworkManager*)data)->workThread();
}

s32 
NetworkManager::workThread() 
{
	SLEEP_THREAD(m_eventLock); // First time wait.
	
	while (!m_bShutDown) {
		if(!m_bPaused) {
			LOCK(m_lock);
			std::list<CKLBHTTPInterface*>::iterator it = m_killEntries.begin();
			while(it != m_killEntries.end()) {
				if((*it)->httpRECV()) {
					KLBDELETE(*it);
					it = m_killEntries.erase(it);
				} else {
					++it;
				}
			}
			UNLOCK(m_lock);
		}
		SLEEP_THREAD(m_eventLock);
	}
	
	m_bShutDownComplete = true;
	return 1;
}
