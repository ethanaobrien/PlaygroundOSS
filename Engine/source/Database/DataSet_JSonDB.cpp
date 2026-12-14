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
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "DataSet_JSonDB.h"

BaseRealDataProducer::BaseRealDataProducer()
{
	m_firstStorage = NULL;
	m_lastStorage = NULL;
	m_records = NULL;
	m_currentRecord = NULL;
	m_lastRecord = NULL;
	m_savedFirstRecordID = INVALID_RECORD_ID;
	m_fieldCount = 0;
	m_ownsStorage = true;
	m_keyName = NULL;
	m_keyFieldIndex = -1;
}

BaseRealDataProducer::~BaseRealDataProducer()
{
	clear();
}

void BaseRealDataProducer::clear()
{
	Record* record = m_records;
	if (record) {
		do {
			record = record->next;
		} while (record);
	}

	StorageBlock* block = m_firstStorage;
	while (block) {
		StorageBlock* next = block->next;
		KLBDELETE(block);
		block = next;
	}
	m_firstStorage = NULL;
	m_fieldCount = 0;
}

void* BaseRealDataProducer::allocateStorage(size_t size)
{
	StorageBlock* block = m_lastStorage;
	if (!block) {
allocateBlock:
		block = KLBNEW(StorageBlock);
		memset(block, 0, sizeof(StorageBlock));
		m_lastStorage = block;
		if (m_firstStorage) m_firstStorage->next = block;
		m_firstStorage = block;
	}

	size_t cursor = block->used;
	if ((sizeof(StorageBlock) - sizeof(StorageBlock*) - cursor) < size) {
		goto allocateBlock;
	}

	u8* allocation = block->storage + cursor;
	u32 misalignment = static_cast<u32>(reinterpret_cast<size_t>(allocation)) & 7;
	size_t padding = 0;
	if (misalignment) padding = 8 - misalignment;
	allocation += padding;
	if ((allocation + size) > reinterpret_cast<u8*>(block + 1)) {
		goto allocateBlock;
	}

	block->used = cursor + padding + size;
	return allocation;
}

const char* BaseRealDataProducer::copyString(const char* source, u32 length)
{
	if (!source) return NULL;
	char* result = static_cast<char*>(allocateStorage(length + 1));
	memcpy(result, source, length);
	result[length] = 0;
	return result;
}

// Placeholder name: the shipped unit has an unreferenced empty function here.
void BaseRealDataProducer_emptyPlaceholder() {}

s32 BaseRealDataProducer::addField(const char* name, u32 length)
{
	klb_assertNull(m_fieldCount < MAX_FIELD_COUNT, "Reached maximum field count");
	m_fieldNames[m_fieldCount] = copyString(name, length);
	m_fieldNameLengths[m_fieldCount] = length;
	m_fieldTypes[m_fieldCount] = 0xff;
	return m_fieldCount++;
}

void BaseRealDataProducer::setFieldType(u32 index, u8 type)
{
	klb_assertNull(index < m_fieldCount, "Error in field index");
	m_fieldTypes[index] = type;
}

bool BaseRealDataProducer::reset()
{
	clear();
	return true;
}














































































































































s64 BaseRealDataProducer::insertRecord(u64 beforeRecordID)
{
	klb_assertNull(m_fieldCount, "Field must be defined");
	if (beforeRecordID >= static_cast<u64>(APPEND_RECORD_ID)) {
		Record* after = NULL;
		if (beforeRecordID == INVALID_RECORD_ID) {
			after = getLastRecord();
		} else if (beforeRecordID != APPEND_RECORD_ID) {
			Record* record = m_records;
			while (record && record->recordID != beforeRecordID) {
				after = record;
				record = record->next;
			}
			if (!after) after = getLastRecord();
		}
		return insertRecord(after);
	}
	klb_assertAlways("INVALID : not first, not eof, not a valid record id range.");
	return INVALID_RECORD_ID;
}

BaseRealDataProducer::Record* BaseRealDataProducer::getLastRecord() const
{
	Record* record = m_lastRecord;
	while (record) {
		Record* next = record->next;
		if (!next) return record;
		record = next;
	}
	return NULL;
}

s64 BaseRealDataProducer::insertRecord(Record* after)
{
	Record* record = static_cast<Record*>(allocateStorage(sizeof(Record)));
	RecordValue* fields = static_cast<RecordValue*>(
		allocateStorage(m_fieldCount * sizeof(RecordValue))
	);
	if (after) {
		record->next = after->next;
		after->next = record;
	} else {
		record->next = m_records;
		m_records = record;
	}
	record->recordID = APPEND_RECORD_ID;
	record->fields = fields;
	m_lastRecord = record;
	m_currentFields = fields;
	return m_lastRecord->recordID;
}

s64 BaseRealDataProducer::appendRecord()
{
	return insertRecord(m_lastRecord);
}

BaseRealDataProducer::Record* BaseRealDataProducer::findRecord(s64 recordID) const
{
	return findRecordInternal(recordID);
}

s64 BaseRealDataProducer::getCurrentRecordID() const
{
	return m_currentRecord ? m_currentRecord->recordID : INVALID_RECORD_ID;
}

s64 BaseRealDataProducer::moveToRecord(s64 recordID)
{
	Record* record = m_currentRecord;
	s64 currentID = record ? record->recordID : INVALID_RECORD_ID;
	if (currentID != recordID) {
		record = m_records;
		while (record && record->recordID != recordID) {
			record = record->next;
		}
	}
	if (record) {
		m_lastRecord = record;
		m_currentFields = record->fields;
		return record->recordID;
	}
	return INVALID_RECORD_ID;
}

void BaseRealDataProducer::setAsInt(u32 index, s64 value)
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_INT, "Type does not match");
	if (m_currentFields) m_currentFields[index].integer = value;
}

void BaseRealDataProducer::setAsFloat(u32 index, float value)
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_FLOAT, "Type does not match");
	if (m_currentFields) m_currentFields[index].real = value;
}

void BaseRealDataProducer::setAsBool(u32 index, bool value)
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_BOOL, "Type does not match");
	if (m_currentFields) m_currentFields[index].boolean = value;
}

void BaseRealDataProducer::setAsString(u32 index, const char* value, size_t length)
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_STR, "Type does not match");
	if (!m_currentFields) return;

	if (!value) {
		m_currentFields[index].string = NULL;
		return;
	}

	StoredString* result = static_cast<StoredString*>(allocateStorage(length + 4));
	result->lengthHigh = static_cast<u8>(length >> 16);
	result->lengthMiddle = static_cast<u8>(length >> 8);
	result->lengthLow = static_cast<u8>(length);
	memcpy(result->text, value, length + 1);
	m_currentFields[index].string = result;
}

bool BaseRealDataProducer::hasFields() const
{
	return m_fieldCount != 0;
}

void BaseRealDataProducer::beginRecord()
{
	m_currentFields = m_pendingFields;
}

void BaseRealDataProducer::commitRecord()
{
	memcpy(m_lastRecord->fields, m_pendingFields,
		m_fieldCount * sizeof(RecordValue));
	m_currentFields = m_lastRecord->fields;
}
























void BaseRealDataProducer::commitRecordKey()
{
	if (m_keyFieldIndex == -1) {
		m_keyFieldIndex = getFieldIndex(m_keyName, strlen(m_keyName));
		klb_assert(m_keyFieldIndex != -1, "Key field '%s' not found for record ID", m_keyName);
	}

	u32 keyFieldIndex = m_keyFieldIndex;
	s64 recordID = m_lastRecord->fields[keyFieldIndex].integer;
	m_lastRecord->recordID = recordID;
	if (m_savedFirstRecordID == INVALID_RECORD_ID) {
		m_savedFirstRecordID = recordID;
	}
}


s64 BaseRealDataProducer::moveNextRecord()
{
	if (m_currentRecord) {
		m_currentRecord = m_currentRecord->next;
	} else {
		m_currentRecord = m_records;
	}
	return m_currentRecord ? m_currentRecord->recordID : INVALID_RECORD_ID;
}

s64 BaseRealDataProducer::moveToFirstRecord()
{
	return restoreFirstRecord();
}

s64 BaseRealDataProducer::selectRecord(s64 recordID)
{
	Record* record = m_currentRecord;
	s64 currentID = record ? record->recordID : INVALID_RECORD_ID;
	if (currentID == recordID) {
		recordID = INVALID_RECORD_ID;
		if (record) recordID = record->recordID;
	} else {
		record = m_records;
		while (record && record->recordID != recordID) {
			record = record->next;
		}
		if (!record) recordID = INVALID_RECORD_ID;
	}
	m_currentRecord = record;
	return recordID;
}




s64 BaseRealDataProducer::getAsInt(u32 index) const
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_INT, "Type does not match");
	klb_assert(m_currentRecord, "No record to read");
	return m_currentRecord->fields[index].integer;
}




float BaseRealDataProducer::getAsFloat(u32 index) const
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_FLOAT, "Type does not match");
	klb_assert(m_currentRecord, "No record to read");
	return m_currentRecord->fields[index].real;
}




bool BaseRealDataProducer::getAsBool(u32 index) const
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_BOOL, "Type does not match");
	klb_assert(m_currentRecord, "No record to read");
	return m_currentRecord->fields[index].boolean;
}

const char* BaseRealDataProducer::getAsString(u32 index, u32& length) const
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	klb_assertNull(m_fieldTypes[index] == IDataSource::TYPE_STR, "Type does not match");

	const StoredString* string = m_currentRecord->fields[index].string;
	if (string) {
		length = (string->lengthHigh << 16) |
			(string->lengthMiddle << 8) | string->lengthLow;
		return string->text;
	}
	length = 0;
	return NULL;
}

s32 BaseRealDataProducer::getFieldIndex(const char* fieldName, size_t length) const
{
	klb_assertNull(fieldName, "Invalid name");
	if (length == 0xffffffffU) length = strlen(fieldName);

	for (u32 index = 0; index < m_fieldCount; ++index) {
		if ((length == m_fieldNameLengths[index]) &&
			(strncmp(m_fieldNames[index], fieldName, length) == 0)) {
			return index;
		}
	}
	return -1;
}

u32 BaseRealDataProducer::getFieldType(u32 index) const
{
	klb_assertNull(index < m_fieldCount, "Field index out of range");
	return m_fieldTypes[index];
}

s32 BaseRealDataProducer::getKeyFieldIndex() const
{
	return m_keyFieldIndex;
}

void BaseRealDataProducer::setKeyName(const char* keyName)
{
	if (!keyName) {
		m_keyName = NULL;
		return;
	}

	size_t length = strlen(keyName) + 1;
	char* copy = static_cast<char*>(allocateStorage(length));
	memcpy(copy, keyName, length);
	m_keyName = copy;
}

BaseRealDataProducer* BaseRealDataProducer::create()
{
	return KLBNEW(BaseRealDataProducer);
}

void BaseRealDataProducer::release(BaseRealDataProducer* producer)
{
	KLBDELETE(producer);
}

JSonDataParser::JSonDataParser()
{
}

JSonDataParser::~JSonDataParser()
{
}

int JSonDataParser::read_start_map(void* context, unsigned int size)
{
	return static_cast<JSonDataParser*>(context)->readStartMap(size);
}

int JSonDataParser::read_null(void* context)
{
	static_cast<JSonDataParser*>(context)->readNull();
	return 1;
}

int JSonDataParser::readNull()
{
	if ((m_state == PARSE_RECORD) && !m_schemaComplete) {
		setCurrentFieldType(IDataSource::TYPE_STR);
	}
	m_producer->setAsString(m_fieldIndex, NULL, 0);
	return 1;
}

int JSonDataParser::read_boolean(void* context, int value)
{
	static_cast<JSonDataParser*>(context)->readBoolean(value);
	return 1;
}

int JSonDataParser::readBoolean(int value)
{
	if ((m_state == PARSE_RECORD) && !m_schemaComplete) {
		setCurrentFieldType(IDataSource::TYPE_BOOL);
	}
	m_producer->setAsBool(m_fieldIndex, value != 0);
	return 1;
}

int JSonDataParser::read_int(void* context, long long value)
{
	static_cast<JSonDataParser*>(context)->readInt(value);
	return 1;
}

int JSonDataParser::readInt(long long value)
{
	if ((m_state == PARSE_RECORD) && !m_schemaComplete) {
		setCurrentFieldType(IDataSource::TYPE_INT);
	}
	m_producer->setAsInt(m_fieldIndex, value);
	return 1;
}

int JSonDataParser::read_double(void* context, double value)
{
	static_cast<JSonDataParser*>(context)->readDouble(value);
	return 1;
}

int JSonDataParser::readStartMap(unsigned int)
{
	if (m_mapDepth++ == 0) {
		++m_recordCount;
		if (m_schemaComplete) {
			bool& insertByID = m_insertByID;
			BaseRealDataProducer* producer = m_producer;
			s64 recordID;
			if (insertByID) {
				insertByID = false;
				recordID = producer->insertRecord(m_beforeRecordID);
			} else {
				recordID = producer->insertRecord(producer->m_lastRecord);
			}
			return recordID != BaseRealDataProducer::INVALID_RECORD_ID;
		}
		m_producer->m_currentFields = m_producer->m_pendingFields;
	} else {
		m_state = PARSE_NESTED;
	}
	return 1;
}

int JSonDataParser::readDouble(double value)
{
	if ((m_state == PARSE_RECORD) && !m_schemaComplete) {
		setCurrentFieldType(IDataSource::TYPE_FLOAT);
	}
	m_producer->setAsFloat(m_fieldIndex, static_cast<float>(value));
	return 1;
}

int JSonDataParser::read_string(void* context, const unsigned char* value,
								size_t length, int constantPool)
{
	static_cast<JSonDataParser*>(context)->readString(value, length, constantPool);
	return 1;
}

int JSonDataParser::readString(const unsigned char* value, size_t length, int)
{
	if ((m_state == PARSE_RECORD) && !m_schemaComplete) {
		setCurrentFieldType(IDataSource::TYPE_STR);
	}
	m_producer->setAsString(m_fieldIndex,
		reinterpret_cast<const char*>(value), length);
	return 1;
}

int JSonDataParser::read_map_key(void* context, const unsigned char* name,
								 size_t length, int constantPool)
{
	return static_cast<JSonDataParser*>(context)->readMapKey(
		name, length, constantPool
	);
}

int JSonDataParser::readMapKey(const unsigned char* name, size_t length,
							   int constantPool)
{
	if (m_state != PARSE_RECORD) {
		return 0;
	}
	if (!m_schemaComplete) {
		// スキーマ構築中のキーは、そのまま新しいフィールドになる。
		m_fieldIndex = m_producer->addField(
			reinterpret_cast<const char*>(name), length
		);
		return 1;
	}
	// 定数プールに解決済みのフィールド番号があればそれを使う。
	s32 fieldIndex = -1;
	if (constantPool >= 0) {
		fieldIndex = bjson_getCPCacheID(m_parser, constantPool);
	}
	if (fieldIndex != -1) {
		m_fieldIndex = fieldIndex;
		return 1;
	}
	fieldIndex = m_producer->getFieldIndex(
		reinterpret_cast<const char*>(name), length
	);
	m_fieldIndex = fieldIndex;
	if (constantPool >= 0) {
		// 名前検索の結果を定数プールへ覚えさせる。
		bjson_setCPCacheID(m_parser, constantPool, fieldIndex);
	}
	return 1;
}

int JSonDataParser::read_end_map(void* context)
{
	static_cast<JSonDataParser*>(context)->readEndMap();
	return 1;
}

int JSonDataParser::readEndMap()
{
	s32 mapDepth = --m_mapDepth;
	if (m_state == PARSE_RECORD) {
		if (!m_schemaComplete) {
			BaseRealDataProducer* producer = m_producer;
			if (m_insertByID) {
				m_insertByID = false;
				producer->insertRecord(m_beforeRecordID);
			} else {
				producer->insertRecord(producer->m_lastRecord);
			}
			m_producer->commitRecord();
			m_schemaComplete = true;
		}
		m_producer->commitRecordKey();
		mapDepth = m_mapDepth;
	}
	if (((mapDepth + static_cast<s32>(m_arrayDepth)) == 1) &&
		(m_state == PARSE_NESTED)) {
		m_state = PARSE_RECORD;
	}
	return 1;
}

int JSonDataParser::read_start_array(void* context, unsigned int size)
{
	return static_cast<JSonDataParser*>(context)->readStartArray(size);
}

int JSonDataParser::read_end_array(void* context)
{
	return static_cast<JSonDataParser*>(context)->readEndArray();
}

int JSonDataParser::readStartArray(unsigned int)
{
	if (m_state != PARSE_RECORD) {
		if (m_state == PARSE_IDLE) {
			m_state = PARSE_RECORD;
		}
	} else {
		m_state = PARSE_NESTED;
	}
	++m_arrayDepth;
	return 1;
}

int JSonDataParser::readEndArray()
{
	s32 arrayDepth = --m_arrayDepth;
	if (((arrayDepth + static_cast<s32>(m_mapDepth)) == 2) &&
		(m_state == PARSE_NESTED)) {
		m_state = PARSE_RECORD;
	}
	return 1;
}

bool JSonDataParser::parse(const u8* source, size_t sourceLength,
						   BaseRealDataProducer* producer, s64 beforeRecordID,
						   u32* recordCount)
{
	if (!source || !sourceLength || !producer) return false;

	static yajl_callbacks callbacks = {
		read_null,
		read_boolean,
		read_int,
		read_double,
		NULL,
		read_string,
		read_start_map,
		read_map_key,
		read_end_map,
		read_start_array,
		read_end_array
	};

	yajl_handle parser = yajl_alloc(&callbacks, NULL, this);
	if (!parser) return false;

	m_parser = parser;
	m_producer = producer;
	m_beforeRecordID = beforeRecordID;
	m_insertByID = true;
	m_state = PARSE_IDLE;
	m_schemaComplete = producer->hasFields();
	m_arrayDepth = 0;
	m_fieldIndex = 0;
	m_mapDepth = 0;
	*recordCount = 0;
	m_recordCount = 0;

	yajl_config(parser, yajl_allow_comments, 1);
	yajl_status status = yajl_parse(parser, source, sourceLength);
	bool result = false;
	if (status == yajl_status_ok) {
		status = yajl_complete_parse(parser);
		if (status == yajl_status_ok) {
			*recordCount = m_recordCount;
			result = true;
		}
	}
	yajl_free(parser);
	return result;
}

DataSourceSubscription::DataSourceSubscription()
: m_notifier(NULL)
, m_callback(NULL)
, m_context(NULL)
{
}

DataSourceSubscription::~DataSourceSubscription()
{
}

void DataSourceSubscription::setNotifier(bool subscribe, IDataSourceUpdateNotifier* notifier)
{
	if (subscribe) {
		if (m_notifier == notifier) return;
		if (m_notifier) {
			IDataSourceUpdateNotifier* previous = m_notifier;
			m_notifier = NULL;
			previous->setSubscription(false, NULL);
		}
		m_notifier = notifier;
		if (notifier) {
			notifier->setSubscription(true, this);
		}
	} else if (m_notifier) {
		IDataSourceUpdateNotifier* previous = m_notifier;
		m_notifier = NULL;
		previous->setSubscription(false, NULL);
	}
}

void DataSourceSubscription::notify(s64 afterRecordID, s64 firstRecordID,
									u32 recordCount)
{
	dispatch(afterRecordID, firstRecordID, recordCount);
}
#include "CKLBDataTask.h"
#include "CKLBUIForm.h"
#include "CKLBUIList.h"
#include "MultithreadedNetwork.h"

enum {
	DATATASK_ADDDATA = 1,
	DATATASK_ADDJSON,
	DATATASK_SETUSRVAL,
	DATATASK_GETUSRVAL,
	DATATASK_BINDNEXTFORM,
	DATATASK_BINDUILIST
};

static IFactory::DEFCMD cmd[] = {
	{ "DATATASK_ADDJSON", DATATASK_ADDJSON },
	{ "DATATASK_ADDDATA", DATATASK_ADDDATA },
	{ "DATATASK_SETUSRVAL", DATATASK_SETUSRVAL },
	{ "DATATASK_GETUSRVAL", DATATASK_GETUSRVAL },
	{ "DATATASK_BINDNEXTFORM", DATATASK_BINDNEXTFORM },
	{ "DATATASK_BINDUILIST", DATATASK_BINDUILIST },
	// Event codes handed to the script callback, and the two record markers
	// scripts pass back to place newly loaded rows.
	{ "EVENT_START", CKLBDataTask::DATA_EVENT_REQUEST },
	{ "EVENT_DATARECEIVED", CKLBDataTask::DATA_EVENT_INSERTED },
	{ "EVENT_TIMEOUT", CKLBDataTask::DATA_EVENT_FAILED },
	{ "DATA_EOF", (int)BaseRealDataProducer::INVALID_RECORD_ID },
	{ "DATA_FIRST", (int)BaseRealDataProducer::APPEND_RECORD_ID },
	{ NULL, 0 }
};

static CKLBTaskFactory<CKLBDataTask> factory(
	"DATA_Task", 0x00280056, cmd);

CKLBDataTask::CKLBDataTask()
: m_subscription(NULL)
, m_request(NULL)
, m_dataSource(NULL)
, m_callback(NULL)
{
}

CKLBDataTask::~CKLBDataTask()
{
}

u32
CKLBDataTask::getClassID()
{
	return 0x00280056;
}

CKLBDataTask*
CKLBDataTask::create(const char* callback, const char* keyFieldName)
{
	CKLBDataTask* task = KLBNEW(CKLBDataTask);
	if(!task) {
		return NULL;
	}
	if(!task->init(callback, keyFieldName)) {
		KLBDELETE(task);
		return NULL;
	}
	return task;
}

bool
CKLBDataTask::init(const char* callback, const char* keyFieldName)
{
	setStrC(m_callback, callback);
	bool hasCallback = m_callback != NULL;
	m_dataSource = KLBNEW(BaseRealDataProducer);
	m_dataSource->setKeyName(keyFieldName);
	if(hasCallback) {
		return regist(NULL, P_UIPREV);
	}
	return false;
}

bool
CKLBDataTask::initScript(CLuaState& lua)
{
	int argc = lua.numArgs();
	if(argc < 1 || argc > 2) {
		return false;
	}

	const char* callback = lua.getString(1);
	const char* keyFieldName = NULL;
	if(argc == 2 && !lua.isNil(2) && lua.isString(2)) {
		keyFieldName = lua.getString(2);
	}
	return init(callback, keyFieldName);
}




















































































































bool
CKLBDataTask::addData(const char* url, s64 beforeRecordID)
{
	// 非同期取得の完了時に execute() が使う挿入位置を覚えておく。
	m_callbackEvent = static_cast<u32>(beforeRecordID);
	bool result = false;

	if(!strncmp("http://", url, 4)) {
		if(!m_request) {
			m_request = NetworkManager::createConnection();
			if(m_request) {
				m_request->httpGET(url, false, NULL);
				CKLBScriptEnv::getInstance().call_eventDataTask(
					m_callback, this, DATA_EVENT_REQUEST, 0);
			}
		}
	} else if(!strncmp("file://", url, 4) || !strncmp("asset://", url, 5)) {
		IPlatformRequest& platform = CPFInterface::getInstance().platform();
		IReadStream* stream = platform.openReadStream(url, platform.useEncryption(), 14);
		if(stream) {
			if(stream->getStatus() == IReadStream::NORMAL) {
				u8* source = KLBNEWA(u8, stream->getSize());
				if(stream->readBlock(source, stream->getSize())) {
					CKLBScriptEnv::getInstance().call_eventDataTask(
						m_callback, this, DATA_EVENT_REQUEST, 0);
					if(addJSON(source, stream->getSize(), beforeRecordID) != -1) {
						delete[] source;
						delete stream;
						return true;
					}
				}
				delete[] source;
			}
			delete stream;
		}
	} else {
		klb_assert(strncmp("db://", url, 4), "NOT IMPLEMENTED");
	}

	return result;
}

s32
CKLBDataTask::addJSON(const u8* source, size_t sourceLength, s64 beforeRecordID)
{
	JSonDataParser* parser = KLBNEW(JSonDataParser);
	u32 parsedCount;
	s32 count = -1;
	if(parser->parse(source, sourceLength, m_dataSource,
					 beforeRecordID, &parsedCount) && m_subscription) {
		s64 firstRecordID = m_dataSource->restoreFirstRecord();
		count = static_cast<s32>(parsedCount);
		m_subscription->dispatch(beforeRecordID, firstRecordID, parsedCount);
		if(count >= 0) {
			CKLBScriptEnv::getInstance().call_eventDataTask(
				m_callback, this, DATA_EVENT_INSERTED, count);
		}
	}
	return count;
}























int
CKLBDataTask::commandScript(CLuaState& lua)
{
	int argc = lua.numArgs();
	if(argc < 2) {
		lua.retBool(false);
		return 1;
	}
	switch(lua.getInt(2))
	{
	default:
		lua.retBool(false);
		break;
	case DATATASK_ADDDATA:
		{
			s64 beforeRecordID = 0;
			if(lua.isString(4)) {
				const char* text = lua.getString(4);
				beforeRecordID = (*text == '-')
					? CKLBUtility::stringNum64(text)
					: CKLBUtility::stringNum(text);
			} else if(lua.isNum(4)) {
				s32 special = lua.getInt(4);
				if(special == BaseRealDataProducer::INVALID_RECORD_ID) {
					beforeRecordID = BaseRealDataProducer::INVALID_RECORD_ID;
				} else if(special == BaseRealDataProducer::APPEND_RECORD_ID) {
					beforeRecordID = BaseRealDataProducer::APPEND_RECORD_ID;
				} else {
					beforeRecordID = (s64)(u64)lua.getDouble(4);
				}
			}
			const char* url = lua.getString(3);
			lua.retBool(addData(url, beforeRecordID));
		}
		break;
	case DATATASK_ADDJSON:
		{
			const char* json = lua.getString(3);
			size_t jsonLength = strlen(json);
			CKLBScriptEnv::getInstance().call_eventDataTask(
				m_callback, this, DATA_EVENT_REQUEST, 0);
			s64 beforeRecordID = 0;
			if(lua.isString(4)) {
				beforeRecordID = CKLBUtility::stringNum(lua.getString(4));
			} else if(lua.isNum(4)) {
				s32 special = lua.getInt(4);
				if(special == BaseRealDataProducer::INVALID_RECORD_ID) {
					beforeRecordID = BaseRealDataProducer::INVALID_RECORD_ID;
				} else if(special == BaseRealDataProducer::APPEND_RECORD_ID) {
					beforeRecordID = BaseRealDataProducer::APPEND_RECORD_ID;
				} else {
					beforeRecordID = (s64)(u64)lua.getDouble(4);
				}
			}
			addJSON((const u8 *)json, jsonLength, beforeRecordID);
		}
		break;
	case DATATASK_SETUSRVAL:
		{
			bool result = false;
			if(argc == 4) {
				s32 index = lua.getInt(3);
				klb_assert(index < 5, "INVALID INDEX");

				// A string value owns its copy: release it before overwriting the slot.
				UserValue& slot = m_userValues[index];
				if(slot.type == USER_VALUE_STRING) {
					KLBDELETEA(slot.value.string);
					slot.value.string = NULL;
				}

				// Store the new value with its type tag.
				if(lua.isString(4)) {
					slot.type = USER_VALUE_STRING;
					slot.value.string = (char *)CKLBUtility::copyString(lua.getString(4));
				} else if(lua.isNum(4)) {
					slot.type = USER_VALUE_NUMBER;
					slot.value.number = lua.getFloat(4);
				} else {
					// Only nil is left.
					klb_assert(lua.getType(4) == LUA_TNIL, "INVALID Property Type");
					slot.type = USER_VALUE_NIL;
				}

				result = true;
			}
			lua.retBool(result);
		}
		break;

	case DATATASK_GETUSRVAL:
		{
			// Returns the value stored by DATATASK_SETUSRVAL with its Lua type,
			// or false when the slot is empty or the argument count is wrong.
			if(argc == 3) {
				s32 index = lua.getInt(3);
				klb_assert(index < 5, "INVALID INDEX");

				UserValue& slot = m_userValues[index];
				if(slot.type == USER_VALUE_STRING) {
					lua.retString(slot.value.string);
				} else if(slot.type == USER_VALUE_NUMBER) {
					lua.retFloat(slot.value.number);
				} else if(slot.type == USER_VALUE_NIL) {
					lua.retNil();
				} else {
					lua.retBool(false);
				}
			} else {
				lua.retBool(false);
			}
		}
		break;
	case DATATASK_BINDNEXTFORM:
		// 次に生成されるフォームがこのデータタスクを参照する。
		CKLBUIForm::setDataTask(this);
		lua.retBool(true);
		break;
	case DATATASK_BINDUILIST:
		{
			bool result = false;
			if(argc == 3) {
				CKLBUIList* list = (CKLBUIList *)lua.getScriptPtr(3);
				if(list) {
					list->bindDataTask(this);
					result = true;
				}
			}
			lua.retBool(result);
		}
		break;
	}
	return 1;
}

void
CKLBDataTask::execute(u32 /* deltaT */)
{
	if(!m_request) {
		return;
	}

	bool complete = m_request->isDataComplete();
	s64 receivedSize = m_request->getSize();
	s32 state = m_request->getHttpState();

	if(complete) {
		if(receivedSize > 0 && state == 0 && m_request->getHttpStatus() == 200) {
			addJSON(m_request->getRecvResource(), receivedSize, m_callbackEvent);
		} else {
			CKLBScriptEnv::getInstance().call_eventDataTask(
				m_callback, this, DATA_EVENT_FAILED, 0);
		}

		NetworkManager::releaseConnection(m_request);
		m_request = NULL;
	}
}

void
CKLBDataTask::die()
{
	if(CKLBUIForm::getDataTask() == this) {
		CKLBUIForm::setDataTask(NULL);
	}

	setSubscription(false, NULL);

	if(m_request) {
		NetworkManager::releaseConnection(m_request);
		m_request = NULL;
	}

	KLBDELETE(m_dataSource);
	m_dataSource = NULL;

	KLBDELETEA(m_callback);
	m_callback = NULL;

	for(u32 i = 0; i < 5; ++i) {
		if(m_userValues[i].type == USER_VALUE_STRING) {
			KLBDELETEA(m_userValues[i].value.string);
			m_userValues[i].value.string = NULL;
		}
	}
}

void
CKLBDataTask::setSubscription(bool subscribe, DataSourceSubscription* subscription)
{
	if(subscribe) {
		if(m_subscription == subscription) return;
		if(m_subscription) {
			setSubscription(false, NULL);
		}
		m_subscription = subscription;
		if(subscription) {
			IDataSourceUpdateNotifier* notifier = this;
			if(subscription->m_notifier != notifier) {
				if(subscription->m_notifier) {
					IDataSourceUpdateNotifier* previous = subscription->m_notifier;
					subscription->m_notifier = NULL;
					previous->setSubscription(false, NULL);
				}
				subscription->m_notifier = notifier;
				notifier->setSubscription(true, subscription);
			}
		}
	} else if(m_subscription) {
		DataSourceSubscription* previous = m_subscription;
		m_subscription = NULL;
		if(previous->m_notifier) {
			IDataSourceUpdateNotifier* notifier = previous->m_notifier;
			previous->m_notifier = NULL;
			notifier->setSubscription(false, NULL);
		}
	}
}

/*
static const char* testStr = "[ { \"hello\": 1, \"valuebool\": true, \"nilfield\": null, \"strfield\": \"hello world\" }, { \"hello\": 2, \"valuebool\": false, \"nilfield\": \"string guys\", \"strfield\": \"hello world 2\" } ]";

class DInitializer {
public:
	DInitializer();
};

// Global variable force constructor exec.
DInitializer _gInit;

DInitializer::DInitializer() {
	IDataSource* pDBObj = JSonDB::openDB((const u8*)testStr, strlen(testStr));
}
*/
