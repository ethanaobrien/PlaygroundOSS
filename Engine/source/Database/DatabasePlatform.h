#ifndef PLAYGROUND_DATABASE_PLATFORM_H
#define PLAYGROUND_DATABASE_PLATFORM_H

#include "sqlite3.h"

// Optional host-owned database boundary. Register before opening any database;
// keep the object alive until every connection is closed. Returned paths use
// the same new[] ownership convention as IPlatformRequest::getFullPath.
class DatabasePlatform {
public:
    virtual ~DatabasePlatform() {}
    virtual const char* resolve(const char* uri, int flags,
                               bool promoteWritable, bool& readOnly) = 0;
    virtual int sync(const char* nativePath, void* stream) = 0;
    virtual const char* error() const = 0;
    virtual const char* keyPath(const char* nativePath) const { return nativePath; }
};

// Registration does not transfer ownership; a second active registration fails.
bool registerDatabasePlatform(DatabasePlatform* platform);
DatabasePlatform* databasePlatform();
const char* resolveDatabaseOpenPath(const char* uri, int flags,
                                   bool promoteWritable, bool* readOnly);

#endif
