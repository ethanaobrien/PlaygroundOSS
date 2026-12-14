//
//  CKLBLuaEnv.cpp
//
#include <typeinfo>
#include <sstream>
#include "CKLBLuaEnv.h"
#include "CKLBLuaTask.h"
#include "ILuaFuncLib.h"
#include "CKLBLuaPropTask.h"
#include "CKLBDrawTask.h"
#include "CKLBUtility.h"
#include "KLBPlatformMetrics.h"
#include <list>
extern void OnGlobalShutdown(void* object, const char* className);
extern void KLBRegisterObjectName(void* object, const char* className, long flags);
#include "KLBBase64.h"
#ifdef _WIN32
#include <Windows.h>

#ifdef DEBUG_LUAEDIT
#include "RemoteDebugger.hpp"
#pragma comment(lib, "rdbglua52dll.lib")
#else
#pragma comment(lib, "lua52.lib")
#endif

#endif
;

CKLBLuaEnv::CKLBLuaEnv()
: m_L               (NULL)
, m_nowFile         (NULL)
, m_state           (NULL)
, m_bLoadScript     (false)
, m_nextLoadScript  (NULL)
, m_sysLoadEnable   (true)
, m_lowGC           (1)
, m_highGC          (1000)
, m_collect         (0)
{
	KLBRegisterObjectName(this, "CKLBLuaEnv", 0);
}

CKLBLuaEnv::~CKLBLuaEnv()
{
	OnGlobalShutdown(this, "CKLBLuaEnv");
    finishLuaEnv();
}

CKLBLuaEnv&
CKLBLuaEnv::getInstance()
{
    static CKLBLuaEnv instance;
    return instance;
}

void
CKLBLuaEnv::finishLuaEnv()
{
    KLBDELETE(m_state);             m_state = NULL;
    KLBDELETEA(m_nextLoadScript);   m_nextLoadScript = NULL;
    m_bLoadScript = false;
    KLBDELETEA(m_nowFile);          m_nowFile = NULL;

	// Lua環境を破棄する前に、ILuaFuncLib によって生成されたリソースの破棄を行う。
	ILuaFuncLib::destroyAllResources();

    if(m_L) {
#ifdef DEBUG_LUAEDIT
		StopLuaEditRemoteDebugger();
#endif
		lua_close(m_L);
		m_L = NULL;
	}
}

bool
CKLBLuaEnv::defineInt(const char * defName, int value)
{
	// 指定された名称のグローバルラベルがすでに存在していればエラーを出す。
	lua_getglobal(m_L, defName);
	if(!lua_isnil(m_L, -1)) {
		lua_pop(m_L, 1);
		// 指定されたグローバルラベルがnilではないということは、
		// 同名で値が定義済みであるため、エラーを出す。
		return false;
	}
	lua_pop(m_L, 1);
	lua_pushinteger(m_L, value);
	lua_setglobal(m_L, defName);
	return true;
}

bool
CKLBLuaEnv::defineNum(const char * defName, float value)
{
	// 指定された名称のグローバルラベルがすでに存在していればエラーを出す。
	lua_getglobal(m_L, defName);
	if(!lua_isnil(m_L, -1)) {
		lua_pop(m_L, 1);
		// 指定されたグローバルラベルがnilではないということは、
		// 同名で値が定義済みであるため、エラーを出す。
		return false;
	}
	lua_pop(m_L, 1);
	lua_pushnumber(m_L, value);
	lua_setglobal(m_L, defName);
	return true;
}

bool
CKLBLuaEnv::defineString(const char * defName, const char * string)
{
	// 指定された名称のグローバルラベルがすでに存在していればエラーを出す。
	lua_getglobal(m_L, defName);
	if(!lua_isnil(m_L, -1)) {
		lua_pop(m_L, 1);
		// 指定されたグローバルラベルがnilではないということは、
		// 同名で値が定義済みであるため、エラーを出す。
		return false;
	}
	lua_pop(m_L, 1);
	lua_pushstring(m_L, string);
	lua_setglobal(m_L, defName);
	return true;
}

const char*
CKLBLuaEnv::getGlobalString(const char* name)
{
	lua_getglobal(m_L, name);
	if (!lua_isnil(m_L, -1) && lua_isstring(m_L, -1)) {
		return lua_tostring(m_L, -1);
	}
	return NULL;
}

s32
CKLBLuaEnv::getGlobalInt(const char* name)
{
	lua_getglobal(m_L, name);
	return lua_isnumber(m_L, -1) ? (s32)lua_tonumber(m_L, -1) : 0;
}

float
CKLBLuaEnv::getGlobalFloat(const char* name)
{
	lua_getglobal(m_L, name);
	return lua_isnumber(m_L, -1) ? (float)lua_tonumber(m_L, -1) : 0.0f;
}










bool
CKLBLuaEnv::setupLuaEnv()
{
	m_L = luaL_newstate();
	if(!m_L) return false;

	if(lua_checkstack(m_L, 200) == 0) {
		klb_assertAlways("can not setup lua stack.");
		return false;
	}
#ifdef DEBUG_LUAEDIT
	StartLuaEditRemoteDebugger(22001, m_L);
	Sleep(1000);
#endif

	m_state = KLBNEWC(CLuaState, (m_L));
    if(!m_state) {
        lua_close(m_L);
        return false;
    }

    // ライブラリをフルセット読み込む
    luaL_openlibs(m_L);
    
	// 全てに先駆けて、NULL を定義する
	lua_pushlightuserdata(m_L, 0);
	lua_setglobal(m_L, "NULL");

    // ファクトリが生成されている全てのタスクに対し、起動関数を登録する
    IFactory::registLuaFunctions(m_L);

	// 別途定義されたLua関数ライブラリを登録する
	ILuaFuncLib::registAllLibs(m_L);
    
	// システム関数の定義
    lua_register(m_L, "sysLoad"			,CKLBLuaEnv::load		);
	lua_register(m_L, "isSysLoading"	,CKLBLuaEnv::isLoading	);
	lua_register(m_L, "addExtMsg"		,CKLBLuaEnv::addExtMsg	);
	lua_register(m_L, "sendException"	,CKLBLuaEnv::sendException);
	lua_register(m_L, "copyToClipBoard"	,CKLBLuaEnv::copyToClipBoard);
	lua_register(m_L, "getFreeMemorySize",CKLBLuaEnv::getFreeMemorySize);
	lua_register(m_L, "getUsedMemorySize",CKLBLuaEnv::getUsedMemorySize);
	lua_register(m_L, "requestExtensionEvent",CKLBLuaEnv::requestExtensionEvent);
	lua_register(m_L, "getSMode"		,CKLBLuaEnv::getSMode	);
    lua_register(m_L, "sysCommand"		,CKLBLuaEnv::command	);
    lua_register(m_L, "syslog"			,CKLBLuaEnv::logging	);
    lua_register(m_L, "sysExit"			,CKLBLuaEnv::exitGame	);
	lua_register(m_L, "include"			,CKLBLuaEnv::includefile);
    lua_register(m_L, "sysInfo"			,CKLBLuaEnv::systemInfo	);
	lua_register(m_L, "sysReboot"		,CKLBLuaEnv::reboot		);
	lua_register(m_L, "sysGCRatio"		,CKLBLuaEnv::setGCRatio	);

    // ビットごとのAND/OR演算子がLuaにはないので、フラグ値計算用に関数を用意しておく。
    lua_register(m_L, "bitOR"			,CKLBLuaEnv::bitOR		);
    lua_register(m_L, "bitAND"			,CKLBLuaEnv::bitAND		);

	// ***********************
	// 注意
	// ***********************
	// 以前ここで定義されていたLua関数のうち、機能がカテゴリ的に分類できるものは、
    // 実装がそれぞれ LuaLib 以下のモジュールに移動されました。
	// Lua script から見た際に使える関数の種類や呼び出し方に変更はありません。
	//
	// CKLBLuaLibTASK	タスク操作ライブラリ
	// CKLBLuaLibDATA	データセット関連ライブラリ
	// CKLBLuaLibDB		SQLite用DBアクセスライブラリ
	// CKLBLuaLibCONV	Json<->Luaを中心としたデータ変換ライブラリ
	// CKLBLuaLibBIN	バイナリファイルライブラリ
#ifdef DEBUG_LUAEDIT
	StartLuaEditRemoteDebugger(22001, m_L);
#endif

    return true;
}

// Screens (script directories) loaded through sysLoad(), collected for the
// screen tracking data sent on iOS.
static std::list<std::string> s_includedScripts;
#if defined(__APPLE__)
static void* s_trackingMutex = NULL;
static std::string* s_lastTrackedPath = NULL;
#endif

void
sendScreenTrackingData()
{
#if defined(__APPLE__)
	if(s_includedScripts.empty()) {
		return;
	}
	CPFInterface::getInstance().platform().mutexLock(s_trackingMutex);
	std::string paths("");
	if(s_lastTrackedPath) {
		paths += *s_lastTrackedPath;
		paths += ";";
		delete s_lastTrackedPath;
		s_lastTrackedPath = NULL;
	}
	std::list<std::string>::iterator it = s_includedScripts.begin();
	for(;;) {
		paths += *it;
		if(++it == s_includedScripts.end()) break;
		paths += ",";
	}
	s_lastTrackedPath = new std::string(s_includedScripts.back());
	s_includedScripts.clear();
	CPFInterface::getInstance().platform().mutexUnlock(s_trackingMutex);

	char luaPath[100];
	strncpy(luaPath, paths.c_str(), sizeof(luaPath));
	luaPath[sizeof(luaPath) - 1] = '\0';

	std::list<const char*> args;
	args.push_back("ScreenTrackingData");
	args.push_back("LuaPath");
	args.push_back(luaPath);
	CPFInterface::getInstance().platform().requestExtensionEvent("FirebaseOnExtensionEventRequest", &args);
#endif
}

#if defined(__APPLE__)
static bool s_trackingMutexReady = false;

static void
addScreenTrackingPath(const char * scriptUrl)
{
	std::string path(scriptUrl);
	size_t nameEnd = path.rfind('/');
	if(nameEnd == std::string::npos) {
		return;
	}
	size_t nameStart = path.rfind('/', nameEnd - 1);
	if(nameStart == std::string::npos) {
		return;
	}
	std::string screen = path.substr(nameStart + 1, nameEnd - nameStart - 1);
	if(strcmp(screen.c_str(), "m_top") == 0 && !s_trackingMutexReady) {
		s_trackingMutex = CPFInterface::getInstance().platform().allocMutex();
		s_trackingMutexReady = true;
	}
	if(!s_trackingMutexReady) {
		return;
	}
	CPFInterface::getInstance().platform().mutexLock(s_trackingMutex);
	if(!s_includedScripts.empty()) {
		if(strcmp(s_includedScripts.back().c_str(), screen.c_str()) == 0) {
			CPFInterface::getInstance().platform().mutexUnlock(s_trackingMutex);
			return;
		}
	} else if(s_lastTrackedPath && strcmp(s_lastTrackedPath->c_str(), screen.c_str()) == 0) {
		CPFInterface::getInstance().platform().mutexUnlock(s_trackingMutex);
		return;
	}
	s_includedScripts.push_back(screen);
	size_t count = s_includedScripts.size();
	if(count <= 6) {
		CPFInterface::getInstance().platform().mutexUnlock(s_trackingMutex);
		return;
	}
	CPFInterface::getInstance().platform().mutexUnlock(s_trackingMutex);
	sendScreenTrackingData();
}
#endif

int
CKLBLuaEnv::setGCRatio(lua_State * L)
{
    CLuaState lua(L);
    CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
    int argc = lua.numArgs();
    if(argc == 2) {
		env.m_lowGC		= lua.getInt(1); 
		env.m_highGC	= lua.getInt(2);
	}
	lua.retBool(argc == 2);
	return 1;
}

int
CKLBLuaEnv::reboot(lua_State * L)
{
	CLuaState lua(L);
	bool bResult = false;
	if(lua.numArgs() == 0) {
		bResult = true;
		CPFInterface::getInstance().client().reboot();
	    CKLBLuaEnv& LuaEnv(CKLBLuaEnv::getInstance());
	    if (LuaEnv.m_sysLoadEnable == false) {
	        LuaEnv.m_sysLoadEnable = true; // こうする事でメンテナンス中に制御可能になれるはず.
	    }
	}
	lua.retBool(bResult);
	return 1;
}

int
CKLBLuaEnv::load(lua_State *L)
{
    CLuaState lua(L);
    CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
    int argc = lua.numArgs();
    if(1 > argc) {
        env.errMsg("URL not given to sysLoad() function.");
        return 0;
    }
    if(1 < argc) {
        env.errMsg("too many argument to sysLoad() function.");
        return 0;
    }

	klb_assertNull(!env.m_nextLoadScript, "sysLoad() It is already called." );

    const char * scriptUrl = lua.getString(1);
	bool bResult = false;
    if(scriptUrl) {
		bResult = env.sysLoad(scriptUrl);
#if defined(__APPLE__)
		addScreenTrackingPath(scriptUrl);
#endif
	}
	lua.retBoolean(bResult);
    return 1;
}

int
CKLBLuaEnv::addExtMsg(lua_State * L)
{
	CLuaState lua(L);
	CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
	int argc = lua.numArgs();
	if(argc != 3) {
		env.errMsg("invalid arguments to addExtMsg");
		return 0;
	}
	const char * key = lua.getString(1);
	const char * value = lua.getString(2);
	bool sendImmediately = lua.getBool(3);
	CPFInterface::getInstance().platform().addExtMsg(key, value, sendImmediately);
	return 0;
}
int
CKLBLuaEnv::sendException(lua_State * L)
{
	CLuaState lua(L);
	CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
	int argc = lua.numArgs();
	if(argc != 1) {
		env.errMsg("invalid arguments to sendException");
		return 0;
	}
	const char * message = lua.getString(1);
	CPFInterface::getInstance().platform().sendException(message);
	return 0;
}
int
CKLBLuaEnv::copyToClipBoard(lua_State * L)
{
	CLuaState lua(L);
	klb_assertNull(lua.numArgs() == 1, "need str to copy");
	const char * text = lua.getString(1);
	CPFInterface::getInstance().platform().copyToClipboard(text);
	return 0;
}

int
CKLBLuaEnv::getFreeMemorySize(lua_State * L)
{
	CLuaState lua(L);
	lua.retDouble(CPFInterface::getInstance().platform().getUsedMemorySize());
	return 1;
}

int
CKLBLuaEnv::getUsedMemorySize(lua_State * L)
{
	CLuaState lua(L);
	lua.retDouble(CPFInterface::getInstance().platform().getFreeMemorySize());
	return 1;
}

int
CKLBLuaEnv::requestExtensionEvent(lua_State * L)
{
	CLuaState lua(L);
	int argc = lua.numArgs();
	klb_assertNull(argc > 0, "invalid arguments");

	const char * eventName = lua.getString(1);
	std::list<const char*> arguments;
	for(int i = 2; i <= argc; ++i) {
		klb_assertNull(lua.isString(i), "wrong argument !");
		arguments.push_back(lua.getString(i));
	}
	CPFInterface::getInstance().platform().requestExtensionEvent(
		eventName, arguments.empty() ? NULL : &arguments
	);
	return 0;
}

int
CKLBLuaEnv::getSMode(lua_State * L)
{
	CLuaState lua(L);
	lua.retBool(CPFInterface::getInstance().platform().getSMode());
	return 1;
}

void
CKLBLuaEnv::dumpLuaStack(char * buffer, u32 bufferSize, bool encode)
{
	if(!m_L) {
		buffer[0] = '\n';
		return;
	}

	lua_Debug debug;
	std::stringstream stream("");
	int level = 1;
	while(lua_getstack(m_L, level, &debug)) {
		lua_getinfo(m_L, "Sln", &debug);
		stream << debug.short_src << "(" << debug.currentline << ")" << " : "
			   << (debug.name ? debug.name : "?") << "\n";
		level++;
	}
	stream << "\n";

	if(encode) {
		KLBNetAPI_encodeBase64(stream.str().c_str(),
			stream.str().size() < bufferSize / 2 ? stream.str().size() : bufferSize / 2,
			buffer, &bufferSize);
	} else {
		strcpy(buffer, stream.str().substr(0, bufferSize - 1).c_str());
	}
}

int 
CKLBLuaEnv::isLoading(lua_State* L) {
	CLuaState lua(L);
	CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
	lua.retBoolean(env.m_nextLoadScript != NULL);
    return 1;
}

int
CKLBLuaEnv::command(lua_State *L)
{
    CLuaState lua(L);
    CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
    int argc = lua.numArgs();

    if(1 > argc) {
        env.errMsg("Target TASK not given to sysCommand() function.");
        return 0;
    }
    CKLBLuaTask * pTask = (CKLBLuaTask *)lua.getScriptPtr(1);
    if(!pTask) return 0;
	CHECKTASK(pTask);

#ifdef INTERNAL_BENCH
	s64 startCommand = CPFInterface::getInstance().platform().nanotime();
#endif
	CKLBTaskMgr::getInstance().setCurrentTask(pTask);
	int res = pTask->commandScript(lua);
	CKLBTaskMgr::getInstance().setCurrentTask(NULL);
#ifdef INTERNAL_BENCH
	logTime('F', CPFInterface::getInstance().platform().nanotime() - startCommand, pTask->getClassID());
#endif
	return res;
}

int
CKLBLuaEnv::logging(lua_State * L)
{
    CLuaState lua(L);
    CKLBLuaEnv& env = CKLBLuaEnv::getInstance();
    int argc = lua.numArgs();

    if(1 > argc) {
        env.errMsg("string not given to echo() function.");
        return 0;
    }
    if(1 < argc) {
        env.errMsg("too many argument to sysLog() function.");
        return 0;
    }
    const char * msg = lua.getString(1);

	cmdLogging(msg);

	return 0;
}

int
CKLBLuaEnv::exitGame(lua_State * /* L */)
{
    // 終了フラグセット
    CKLBTaskMgr::getInstance().setExit();
	CPFInterface::getInstance().platform().exitGame();
    return 0;
}


int
CKLBLuaEnv::bitOR(lua_State * L)
{
    CLuaState lua(L);
    int argc = lua.numArgs();
    int val = 0;
    for(int i = 1; i <= argc; i++) {
        val |= lua.getInt(i);
    }
    lua.retInt(val);
    return 1;
}

int
CKLBLuaEnv::bitAND(lua_State *L)
{
    CLuaState lua(L);
    int argc = lua.numArgs();
    int val = 0xffffffff;
    for(int i = 1; i <= argc; i++) {
        val &= lua.getInt(i);
    }
    if(argc == 0) val = 0;
    lua.retInt(val);
    return 1;
}

int
CKLBLuaEnv::systemInfo(lua_State * L)
{
    CLuaState lua(L);
    CKLBDrawResource& res = CKLBDrawResource::getInstance();

    lua.tableNew();
    
    lua.retString("width");
    lua.retInt(res.width());
    lua.tableSet();

    lua.retString("height");
    lua.retInt(res.height());
    lua.tableSet();

    // 上記以外にシステム情報として取りたい値があれば、
    // 同様に名称、値の順にスタックに積み、lua.tableSet();

    // スタック上に残る唯一の値であるテーブルが戻り値となる。
    
    return 1;
}






































































































































IReadStream *
CKLBLuaEnv::openScript(const char * scriptUrl)
{
	IPlatformRequest& pForm = CPFInterface::getInstance().platform();
	IReadStream * pRds = 0;

#ifdef COMPILED_LUA
	char * script_path = (char *)CKLBUtility::copyString(scriptUrl);
	char * ext = strstr(script_path, ".lua");
	if(ext) {
		strcpy(ext, ".lc");
	} else {
		KLBDELETEA(script_path);
		script_path = NULL;
	}

	// 中間コードバイナリ名でのオープンを試みる(.lc)
	pRds = pForm.openReadStream(script_path);
	KLBDELETEA(script_path);	// パス名は用済み

	if(pRds && pRds->getStatus() == IReadStream::NORMAL) {
		return pRds;
	}
	// オープンに失敗している場合
	delete pRds;
#endif

	// 元の名前でのオープンを試みる(.lua)
	pRds = pForm.openReadStream(scriptUrl, pForm.useEncryption(), 8);
	if (pRds == NULL || pRds->getStatus() != IReadStream::NORMAL) {
		delete pRds;
		klb_assertAlways("SCRIPT ERROR: script not found. : %s", scriptUrl);
		return NULL;	// オープンに失敗したら必ずNULLが返る
	}

	return pRds;
}

#ifdef INTERNAL_BENCH
struct BENCH_RECORD {
	s64		time;
	u32		classID;
	char	type;
	const char*	name;
};
BENCH_RECORD	gBenchArray[10000];
int				gBenchFill;
bool			gBenchLog = true;

void logDo() {
	gBenchLog = true;
}

s64 gLastTime;

void logStartTime() {
	gLastTime = CPFInterface::getInstance().platform().nanotime();
}

void logEndTime(char type, const char* name) {
	if (gBenchFill < 10000) {
		s64 deltaT = CPFInterface::getInstance().platform().nanotime() - gLastTime;
		gBenchArray[gBenchFill].classID = 0;
		gBenchArray[gBenchFill].type    = type;
		gBenchArray[gBenchFill].name    = name;
		gBenchArray[gBenchFill++].time  = deltaT;
	}
}

void logTime(char type, s64 time, u32 classID) {
	if (gBenchLog) {
	if (gBenchFill < 10000) {
		gBenchArray[gBenchFill].classID = classID;
		gBenchArray[gBenchFill].type = type;
		gBenchArray[gBenchFill++].time = time;
	}
	}
}

void logTimeDump() {
	DEBUG_PRINT("===========================================================");
	DEBUG_PRINT("====          Benchmark execution setup function       ====");
	DEBUG_PRINT("===========================================================");
	DEBUG_PRINT("");
	DEBUG_PRINT("[C]:Compile     [L]:Load   [S]:Setup Time [P]:Pure Lua time");
	DEBUG_PRINT("[T]:Create Task [F]:Command Task [A] Asset Load");

	DEBUG_PRINT("[L] Time:%f mS", ((gBenchArray[0].time / 1000) / 1000.0f));
	DEBUG_PRINT("[C] Time:%f mS", ((gBenchArray[1].time / 1000) / 1000.0f));
	DEBUG_PRINT("[S] Time:%f mS", ((gBenchArray[2].time / 1000) / 1000.0f));
	DEBUG_PRINT("[P] Time:%f mS", ((gBenchArray[3].time / 1000) / 1000.0f));
	for (int n=4; n < gBenchFill; n++) {
		const char* name    = IFactory::getClassName(gBenchArray[n].classID);
		const char* tab     = "";
		const char* assName = "";
		if (gBenchArray[n].type == 'A') { 
            tab = "  "; 
            if (gBenchArray[n].name) { assName = gBenchArray[n].name; } 
        }
		DEBUG_PRINT("%s[%c] Time:%f mS ClassName:%s [%s]", tab, gBenchArray[n].type, ((gBenchArray[n].time / 1000) / 1000.0f),  name ? name : "---", assName);
	}
	gBenchFill = 0;
}
#endif

bool
CKLBLuaEnv::loadScript(const char *scriptUrl)
{
    static int callcount = 0;
    callcount++;
#ifdef INTERNAL_BENCH
	s64 loadTime = CPFInterface::getInstance().platform().nanotime();
#endif
#ifndef DEBUG_LUAEDIT

    IReadStream * pRds = openScript(scriptUrl);
    if(!pRds) { return false; }
/*
	CPFInterface::getInstance().platform().openReadStream(scriptUrl);
	if (pRds == NULL || pRds->getStatus() != IReadStream::NORMAL) {
	    if(pRds->getStatus() != IReadStream::NORMAL) {
	        delete pRds;
			DEBUG_PRINT("SCRIPT ERROR: script not found. : %s", scriptUrl);
			klb_assertAlways("SCRIPT ERROR: script not found. : %s", scriptUrl);
	    }
		return false;
	}
*/
	size_t ssize = pRds->getSize();
    u8 * buf = KLBNEWA(u8,ssize + 1);
	if(!buf) {
        delete pRds;
        return false;
    }

    // 最後まで読む
    int ret = pRds->readBlock(buf, ssize);
    delete pRds;
	buf[ ssize ] = 0;
    if(ret == 0) { return false; }

	int cmp = strncmp(scriptUrl, "file://install/", 15);
	int offset = (cmp != 0) ? 0 : 15;
	CPFInterface& pfif = CPFInterface::getInstance();
	pfif.platform().leaveBreadcrumb(scriptUrl + offset);
	CPFInterface::getInstance().platform().registerScriptSource((const char *)buf, ssize, scriptUrl);
    
    
	#ifdef INTERNAL_BENCH
	s64 compileTime = CPFInterface::getInstance().platform().nanotime();
#endif

    int result = luaL_loadbuffer(m_L, (const char *)buf, ssize, scriptUrl);
	KLBDELETEA(buf);
#else
	const char * path = CPFInterface::getInstance().platform().getFullPath(scriptUrl);
	DEBUG_PRINT("[SCRIPT] load: %s", path);

	#ifdef INTERNAL_BENCH
	s64 compileTime = CPFInterface::getInstance().platform().nanotime();
#endif

	int result = luaL_loadfile(m_L, path);
	delete [] path;
#endif
    if(result) {
		const char * errmsg = lua_tostring(m_L, -1);	// エラーメッセージ取得
		char buf[1024];
		switch(result)
        {
            case LUA_ERRSYNTAX: {
                sprintf(buf, "SYNTAX ERROR: %s", errmsg);
                break;
            }
            case LUA_ERRMEM: {
                sprintf(buf, "MEMORY ERROR: %s", errmsg);
                break;
			}
			case LUA_ERRFILE: {
                sprintf(buf, "I/O ERROR: %s", errmsg);
				break;
			}
			default:
                sprintf(buf, "INTERNAL ERROR: %s", errmsg);
				break;
        }
		errMsg(buf);
		klb_assertAlways("SCRIPT ERROR: %s", buf);
        return false;
    }
    
	m_leave = false;

#ifdef INTERNAL_BENCH
	s64 startSetup = CPFInterface::getInstance().platform().nanotime();
	if (gBenchLog) {
		gBenchFill = 4;
	}
#endif

    //　グローバル域を実行
	result = lua_pcall(m_L, 0, 0, 0);

	if(result) {
    	const char * msg = NULL;
        
    	switch(result)
    	{
            default:            msg = "unknown error: %s (%s)";             break;
            case LUA_ERRRUN:    msg = "runtime error: %s (%s)";             break;
            case LUA_ERRMEM:    msg = "memory allocation error: %s (%s)";   break;
            case LUA_ERRERR:    msg = "error in error: %s (%s)";            break;
    	}
        // 呼び出しエラー: 指定の関数呼び出しに失敗
        char buf[1024];
		const char * errmsg = lua_tostring(m_L, -1);
        sprintf(buf, msg, errmsg, scriptUrl);
        errMsg(buf);
		klb_assertAlways("%s", buf);
        return false;
    }

	const char * namebuf = CKLBUtility::copyString(scriptUrl);
    if(namebuf) {
        if(m_nowFile) { KLBDELETEA(m_nowFile); }
        m_nowFile = namebuf;
    }

    m_state->callback("setup", NULL);  // setup 関数を呼ぶ
#ifdef INTERNAL_BENCH
	s64 endSetup   = CPFInterface::getInstance().platform().nanotime();

	if (gBenchLog) {
		gBenchArray[0].time = compileTime - loadTime;
		gBenchArray[1].time = startSetup - compileTime;
		gBenchArray[2].time = endSetup - startSetup;
		s64 sum = 0;
		for (int n = 4; n < gBenchFill; n++) {
			sum += gBenchArray[n].time;
		}
		gBenchArray[3].time = gBenchArray[2].time - sum;
		// gBenchLog = false;
		logTimeDump();
	}

#endif

    return true;
}

void
CKLBLuaEnv::execScript(int deltaT)
{
	bool skip = false;

	// 前回のフレームで新しいスクリプトのロードが指定されていたら、ここで現在のスクリプトと入れ替える。
    if(m_bLoadScript) {
		int fid = CKLBTaskMgr::getInstance().getFrameID();
		// 予約が行われた時点のフレームから更新されていれば、実際のロードを行う。
		// このチェックを行わないと、予約が P_SCRIPT フェーズより以前に行われている場合
		// 同フレームでロードが発生してしまうため、必ずフレームの更新が行われていることを
		// 条件とする。
		if(fid != m_loadReserveFrame) {
			const char * loadname = m_nextLoadScript;
			m_nextLoadScript = NULL;
			m_bLoadScript    = false;
			// 内部で sysLoad が呼ばれたら再びm_nextLoadScriptとm_bLoadScriptが設定されるが、
			// 今回分についてはもはや問題ではない。
			loadScript(loadname);
			KLBDELETEA(loadname);
		} else {
			// Still in the same frame as sysload was executed ('leave' already executed)
			// Skip 'execute'
			skip = true;
		}
    }

	// 現在のスクリプトの execute 関数を呼び出す
	if (!skip) {
		m_state->callback("execute", "I", deltaT);
	}

    // ガベージコレクタを走らせる
	m_collect += m_lowGC;
	if (m_collect >= m_highGC) {
		m_collect -= m_highGC;
		lua_gc(m_L, LUA_GCCOLLECT, 0);
	}
}

bool
CKLBLuaEnv::sysLoad(const char * scriptUrl)
{
    if(!m_sysLoadEnable) { return false; }
    if(!scriptUrl)       { return false; }  // ファイル名が文字列ではない

    // ここまできたら、ロードすべきスクリプトが確定しているため、
    // コマンドを保存する。次回execute()の実行直前に新しいスクリプトがロードされる。
    char * url = KLBNEWA(char, strlen(scriptUrl) + 1 );
    if(!url) { return false; }
	
    strcpy(url, scriptUrl);
    m_nextLoadScript = (const char *)url;
    m_bLoadScript    = true;

	// 予約を行ったフレームIDを記録する。
	CKLBTaskMgr& mgr = CKLBTaskMgr::getInstance();
	m_loadReserveFrame = mgr.getFrameID();

    // この場でleaveを呼ぶ
	if(!m_leave) {
		m_leave = true;
	    m_state->callback("leave", "");
	}
    return true;
}

// メンテナンスモードに突入
bool
CKLBLuaEnv::intoMaintenance()
{
	// 既にメンテナンスモードであれば何もしない
    if(!m_sysLoadEnable) { return true; }

	// 必ずこのpathのスクリプトになる
	sysLoad("asset://Maintenance.lua");
	// ロード予約ができた。以降、sysLoad()の呼び出しによる再設定を禁止
	m_sysLoadEnable = false;
	return true;
}

// メンテナンスモード解除
bool
CKLBLuaEnv::exitMaintenance()
{
	m_sysLoadEnable = true;
	CPFInterface::getInstance().client().reboot();
	return true;
}

bool
CKLBLuaEnv::intoUpdate()
{
	if(!m_sysLoadEnable) { return true; }

	sysLoad("asset://Update.lua");
	m_sysLoadEnable = false;
	return true;
}

void
CKLBLuaEnv::errMsg(const char *str)
{
	(void)str;
    lua_Debug dbg;
    if(lua_getstack(m_L, 1, &dbg)) {
        lua_getinfo(m_L, "Sl", &dbg);
    }
    // int lnum = dbg.currentline;
}









int
CKLBLuaEnv::includefile(lua_State * L)
{
	CLuaState lua(L);
	const char * modname = lua.getString(1);
#ifndef DEBUG_LUAEDIT
	IReadStream * pStream = openScript(modname);
#if defined(__APPLE__)
	if(!pStream) {
		lua.retBoolean(false);
		return 1;
	}
#endif
	/*
	IReadStream * pStream;
	pStream = CPFInterface::getInstance().platform().openReadStream(modname);
	if(!pStream || pStream->getStatus() != IReadStream::NORMAL) {
		delete pStream;
		DEBUG_PRINT("SCRIPT ERROR: script not found. : %s", modname);
		klb_assertAlways("SCRIPT ERROR: script not found. : %s", modname);
		lua.retBoolean(false);
		return 1;
	}
	*/
	u32 fsize = pStream->getSize();
	u8 * pool = KLBNEWA(u8, fsize + 1);
	pStream->readBlock(pool, fsize);
	pool[fsize] = 0;
	delete pStream;

	// バッファ pool の内容をチャンク modname として読み込む
	int result = luaL_loadbuffer(L, (const char *)pool, fsize, modname);
	CPFInterface::getInstance().platform().registerScriptSource((const char *)pool, fsize, modname);
	KLBDELETEA(pool);
#else
	const char * path = CPFInterface::getInstance().platform().getFullPath(modname);
	DEBUG_PRINT("[SCRIPT] include: %s", path);
	MEASURE_THREAD_CPU_BEGIN(TASKTYPE_LUA_LOAD);
	int result = luaL_loadfile(L, path);
	MEASURE_THREAD_CPU_END(TASKTYPE_LUA_LOAD);
	delete [] path;
#endif
    if(result) {
		const char * errmsg = lua_tostring(L, -1);	// エラーメッセージ取得
		char buf[1024];
		switch(result)
        {
            case LUA_ERRSYNTAX: {
                sprintf(buf, "SYNTAX ERROR: %s", errmsg);
                break;
            }
            case LUA_ERRMEM: {
                sprintf(buf, "MEMORY ERROR: %s", errmsg);
                break;
			}
			case LUA_ERRFILE: {
                sprintf(buf, "I/O ERROR: %s", errmsg);
				break;
			}
			default:
                sprintf(buf, "INTERNAL ERROR: %s", errmsg);
				break;
        }
		getInstance().errMsg(buf);
		klb_assertAlways("SCRIPT ERROR: %s", buf);
		lua.retBoolean(false);
        return 1;
    }
    

    //　グローバル域を実行
	result = lua_pcall(L, 0, 0, 0);

	bool bRet = true;
	if(result) {
    	const char * msg = NULL;
        
    	switch(result)
    	{
            default:            msg = "unknown error: %s (%s)";             break;
            case LUA_ERRRUN:    msg = "runtime error: %s (%s)";             break;
            case LUA_ERRMEM:    msg = "memory allocation error: %s (%s)";   break;
            case LUA_ERRERR:    msg = "error in error: %s (%s)";            break;
    	}
        // 呼び出しエラー: 指定の関数呼び出しに失敗
        char buf[1024];
		const char * errmsg = lua.getString(-1);
        sprintf(buf, msg, errmsg, "[SYS]include");
        CKLBLuaEnv::getInstance().errMsg(buf);
		klb_assertAlways("%s", buf);
		bRet = false;
    }

	lua.retBoolean(bRet);
	return 1;
}

void 
CKLBLuaEnv::cmdLogging(const char* msg)
{
	char buf[256];
	const char * ptr;
	size_t len = strlen(msg);
	ptr = msg;
	while(len > 255) {
		strncpy(buf, ptr, 255);
		buf[255] = 0;
		ptr += 255;
		len -= 255;
	}
}

void 
CKLBLuaEnv::cmdSystemInfo(int* width, int* height)
{
    CKLBDrawResource& res = CKLBDrawResource::getInstance();
    *width  = res.width();
    *height = res.height();
}

void 
CKLBLuaEnv::cmdExit()
{ 
	CKLBTaskMgr::getInstance().setExit(); 
}
