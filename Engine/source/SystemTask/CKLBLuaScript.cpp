//
//  CKLBLuaScript.cpp
//

#include "CKLBLuaScript.h"


CKLBLuaScript::CKLBLuaScript() : CKLBTask() {}
CKLBLuaScript::~CKLBLuaScript() {}

bool
CKLBLuaScript::onPause(bool /*bPause*/)
{
	return false;
}

void
CKLBLuaScript::execute(u32 deltaT)
{
    CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
    env.execScript(deltaT);
}

void
CKLBLuaScript::die() {
    // Lua実行環境終了
    //CKLBLuaEnv::getInstance().finishLuaEnv();
}






CKLBLuaScript *
CKLBLuaScript::create(const char *bootScriptURL)
{
    // 初期スクリプトのロードおよび初期化処理実行。
    // これ以後、スクリプトからタスクの起動が出来る。
    if(!CKLBLuaEnv::getInstance().setupLuaEnv()) return NULL;
    if(!CKLBLuaEnv::getInstance().loadScript(bootScriptURL)) {
		// boot script が読めないため、assertを出す。
		klb_assertAlways("NOT FOUND! [ start.lua ]");
		return NULL;
	}
    // 初期スクリプトのロードおよび、初期化関数setup()の実行に成功したら、
    // タスク処理タスクを起動する。
    CKLBLuaScript * pTask = KLBNEW(CKLBLuaScript);
    if(!pTask) return NULL;

    // スクリプトタスクは、必ず P_SCRIPT フェーズで動作する。
    if(!pTask->regist(NULL, P_SCRIPT)) {
        KLBDELETE(pTask);
        return NULL;
    }
    return pTask;
}

u32
CKLBLuaScript::getClassID()
{
	return CLS_KLBTASKSCRIPT;
}
