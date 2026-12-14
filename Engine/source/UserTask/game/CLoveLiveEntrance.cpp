#include "CLoveLiveEntrance.h"

bool
GameSetup(void)
{
	CLoveLiveEntrance& entrance = CLoveLiveEntrance::getInstance();
	CPFInterface& interface = CPFInterface::getInstance();
	interface.setClientRequest(&entrance);

	bool installed = interface.platform().registerFont("MotoyaLMaru W3 mono", "file://install/MTLmr3m.ttf", true, true);
	klb_assert(installed,
		"[LoveLive base] GAME FONT MTLmr3m.ttf NOT INSTALLED");
	return true;
}

CLoveLiveEntrance&
CLoveLiveEntrance::getInstance()
{
	static CLoveLiveEntrance instance;
	return instance;
}

CLoveLiveEntrance::CLoveLiveEntrance()
{
}

CLoveLiveEntrance::~CLoveLiveEntrance()
{
}

bool
CLoveLiveEntrance::initLocalSystem(CKLBAssetManager& /* assetManager */)
{
	return true;
}

void
CLoveLiveEntrance::localFinish()
{
}
