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
//  CKLBLuaTask.cpp
//

#include "CKLBLuaTask.h"

CKLBLuaTask::CKLBLuaTask() 
: CKLBTask      ()
, m_cbFuncName	(NULL)
{
}

CKLBLuaTask::~CKLBLuaTask() {
	setKillCallback(NULL);	// Free string.
}

CKLBTask::TASKTYPE
CKLBLuaTask::getTaskType()
{
    return TASK_LUA_BASIC;
}

int
CKLBLuaTask::commandScript(CLuaState& /*lua*/)
{
    return 0;
}

void 
CKLBLuaTask::setKillCallback(const char* cbFuncName) {
	KLBDELETEA(m_cbFuncName);
	if (cbFuncName) {
		m_cbFuncName = CKLBUtility::copyString(cbFuncName);
	} else {
		m_cbFuncName = NULL;
	}
}

void 
CKLBLuaTask::performKillCallback() {
	if (m_cbFuncName) {
		CKLBScriptEnv::getInstance().call_onDie(m_cbFuncName, this);
		KLBDELETEA(m_cbFuncName);
		m_cbFuncName = NULL;
	}
}


IFactory * IFactory::m_begin = NULL;

IFactory::IFactory () {}
IFactory::~IFactory() {}

void
IFactory::addLink(const char * luaFuncName, int (*luaFunc)(lua_State * L), DEFCMD * arrCmdItem, u32 classID,
				  const char * secondaryLuaFuncName, int (*secondaryLuaFunc)(lua_State * L)) {
    m_funcName      = luaFuncName;
    m_luaFunc       = luaFunc;
	m_secondaryFuncName = secondaryLuaFuncName;
	m_secondaryLuaFunc = secondaryLuaFunc;
    m_arrCmdItem    = arrCmdItem;
    m_classID       = classID;
    m_pNext         = m_begin;
    m_begin         = this;
}

u32 
IFactory::getClassID(const char* luaFuncName, bool assertIfNotFound) {
	IFactory* pFactory = m_begin;
	while (pFactory) {
		if (strcmp(pFactory->m_funcName,luaFuncName)==0) {
			return pFactory->m_classID;
		}
		pFactory = pFactory->m_pNext;
	}

	klb_assertNull(!assertIfNotFound, "Can not find class ID from name %s", luaFuncName);
	return 0;
}

const char* 
IFactory::getClassName(u32 classID) {
	IFactory* pFactory = m_begin;
	while (pFactory) {
		if (pFactory->m_classID == classID) {
			return pFactory->m_funcName;
		}
		pFactory = pFactory->m_pNext;
	}

	// klb_assertAlways("Can not find name from class ID %8x", classID);
	return NULL;
}

bool
IFactory::registLuaFunctions(lua_State *L)
{
    IFactory * pFactory = m_begin;
	// Keep platform initialization even though registration diagnostics are disabled.
	CPFInterface::getInstance();
    while(pFactory) {
		// 生成用関数を指定の名称で登録する。
        lua_register(L, pFactory->m_funcName, pFactory->m_luaFunc);
		if (pFactory->m_secondaryFuncName) {
			lua_register(L, pFactory->m_secondaryFuncName, pFactory->m_secondaryLuaFunc);
		}

		// 指定されたコマンド値を、指定された名称で登録する
		for(const DEFCMD * pCmd = pFactory->m_arrCmdItem; pCmd && pCmd->name ; pCmd++) {
			// 指定された名称のグローバルラベルがすでに存在していればエラーを出す。
			lua_getglobal(L, pCmd->name);
			if(!lua_isnil(L, -1)) {
				lua_pop(L, 1);
				continue;
			}
			lua_pop(L, 1);
			lua_pushinteger(L, pCmd->cmd);
			lua_setglobal(L, pCmd->name);
		}
        pFactory = pFactory->m_pNext;
    }
    return true;
}

bool
CKLBLuaTask::setStrC(const char*& dst, const char * val)
{
	const char * str;
	if (val) {
		str = CKLBUtility::copyString(val);
        if (!str) { return false; }
        if (dst)  { KLBDELETEA(dst); }
	} else {
		str = NULL;
	}
	dst = str;
	return true;
}

const char **
CKLBLuaTask::replaceAssets(CLuaState& lua, int pos, int * retcnt)
{
	const int REPLACE_BLOCK = 10;
	const char ** list = KLBNEWA(const char *, REPLACE_BLOCK);
	int max     = REPLACE_BLOCK;
	int cnt     = 0;
	int cntmax  = 0;
	lua.retValue(pos);
	lua.retNil();
	while(lua.tableNext()) {
		const char * string = lua.getString(-1);

		lua.retValue(-2);
		int index = lua.getInt(-1);
		lua.pop(1);

		cnt = index - 1;
		if(cntmax < cnt) { cntmax = cnt; }
		while(cnt >= max) {
			const char ** tmplist = KLBNEWA(const char *, max + REPLACE_BLOCK);
			for(int i = 0; i < max; i++) { tmplist[i] = list[i]; }
			KLBDELETEA(list);
			list = tmplist;
			max += REPLACE_BLOCK;
		}
		list[cnt] = CKLBUtility::copyString(string);
		lua.pop(1);
	}
	lua.pop(1);

	*retcnt = (cntmax + 1) / 2;
	return list;
}
