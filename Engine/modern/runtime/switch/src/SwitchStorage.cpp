#include "Playground/Switch/SwitchStorage.h"

#include "sqlite3.h"

#include <switch.h>

#include <cerrno>
#include <cstdio>
#include <cstring>

namespace playground::switch_runtime {
namespace {

std::string resultError(const char *operation, Result result) {
  char text[160];
  std::snprintf(text, sizeof(text), "%s failed with result 0x%08x", operation,
                result);
  return text;
}

bool pathIsBelowRoot(const std::string &path, const std::string &root) {
  if (root.empty() || path.size() <= root.size() ||
      path.compare(0, root.size(), root) != 0)
    return false;
  return root.back() == '/' || path[root.size()] == '/';
}

int absolutePath(sqlite3_vfs *, const char *name, int size, char *output) {
  // Resolution already produced an absolute libnx device path. The Unix VFS
  // would otherwise treat "sdmc:/..." as relative and prepend the cwd.
  if (!name || (*name != '/' && !std::strstr(name, ":/")) ||
      std::strlen(name) >= static_cast<std::size_t>(size))
    return SQLITE_CANTOPEN;
  std::strcpy(output, name);
  return SQLITE_OK;
}

sqlite3_vfs g_sqliteVfs;

} // namespace

std::string describeLastFileError() {
  const int errorNumber = errno;
  const Result result = fsdevGetLastResult();
  char text[160];
  std::snprintf(text, sizeof(text),
                "errno=%d (%s), Horizon result 0x%08x (module=%u, "
                "description=%u)",
                errorNumber, std::strerror(errorNumber), result,
                R_MODULE(result), R_DESCRIPTION(result));
  return text;
}

bool pathExists(const std::string &path) {
  FsFileSystem *device = nullptr;
  char native[FS_MAX_PATH];
  FsDirEntryType type{};
  return fsdevTranslatePath(path.c_str(), &device, native) != -1 && device &&
         R_SUCCEEDED(fsFsGetEntryType(device, native, &type));
}

bool installSqliteVfs() {
  if (g_sqliteVfs.zName)
    return true;
  sqlite3_vfs *base = nullptr;
  if (sqlite3_initialize() != SQLITE_OK ||
      !(base = sqlite3_vfs_find("unix-none")))
    return false;
  g_sqliteVfs = *base;
  g_sqliteVfs.pNext = nullptr;
  g_sqliteVfs.zName = "playground-switch";
  g_sqliteVfs.xFullPathname = absolutePath;
  if (sqlite3_vfs_register(&g_sqliteVfs, 1) != SQLITE_OK) {
    g_sqliteVfs = {};
    return false;
  }
  return true;
}

bool SwitchStorage::mountInstalledTitle(std::string &error) {
  unmount();
  if (!envIsNso()) {
    error = "Installed-title storage was requested from an NRO";
    return false;
  }
  Result result = accountInitialize(AccountServiceType_Application);
  if (R_FAILED(result)) {
    error = resultError("accountInitialize", result);
    return false;
  }
  m_accountReady = true;
  AccountUid user{};
  result = accountGetPreselectedUser(&user);
  if (R_FAILED(result) || !accountUidIsValid(&user)) {
    error = R_FAILED(result) ? resultError("accountGetPreselectedUser", result)
                             : "The title was launched without a selected user";
    unmount();
    return false;
  }
  char directory[64];
  std::snprintf(directory, sizeof(directory), "%016llx%016llx",
                static_cast<unsigned long long>(user.uid[1]),
                static_cast<unsigned long long>(user.uid[0]));
  if (!mountRoot(std::filesystem::path("sdmc:/switch/PlaygroundOSS/users") /
                     directory,
                 error)) {
    unmount();
    return false;
  }
  return true;
}

bool SwitchStorage::mountDevelopmentNro(
    const std::filesystem::path &explicitSdRoot, std::string &error) {
  unmount();
  if (envIsNso()) {
    error = "SD development storage is forbidden for an installed title";
    return false;
  }
  if (explicitSdRoot.empty() ||
      explicitSdRoot.string().rfind("sdmc:/", 0) != 0) {
    error = "NRO development storage requires an explicit sdmc:/ path";
    return false;
  }
  return mountRoot(explicitSdRoot, error);
}

bool SwitchStorage::mountRoot(const std::filesystem::path &root,
                              std::string &error) {
  if (!fsdevGetDeviceFileSystem("sdmc")) {
    const Result result = fsdevMountSdmc();
    if (R_FAILED(result)) {
      error = resultError("fsdevMountSdmc", result);
      return false;
    }
  }
  m_roots.state = root / "state";
  m_roots.cache = root / "cache";
  m_roots.installContainer = m_roots.cache / "application";
  m_roots.content = m_roots.cache / "content";
  std::error_code fsError;
  for (const auto *path :
       {&m_roots.state, &m_roots.installContainer, &m_roots.content}) {
    std::filesystem::create_directories(*path, fsError);
    if (fsError) {
      error = "Could not create storage root " + path->string() + ": " +
              fsError.message();
      m_roots = {};
      return false;
    }
  }
  m_mounted = true;
  return true;
}

bool SwitchStorage::removeTree(const std::filesystem::path &path,
                               std::string &error) {
  const std::string full = path.lexically_normal().generic_string();
  if (!m_mounted ||
      (!pathIsBelowRoot(full, m_roots.cache.generic_string()) &&
       !pathIsBelowRoot(full, m_roots.state.generic_string()))) {
    error = "Storage removal rejected a root or outside path";
    return false;
  }
  std::error_code fsError;
  std::filesystem::remove_all(path, fsError);
  if (fsError) {
    error = "Storage removal failed: " + fsError.message();
    return false;
  }
  return true;
}

void SwitchStorage::unmount() {
  if (m_accountReady) {
    accountExit();
    m_accountReady = false;
  }
  m_mounted = false;
  m_roots = {};
}

} // namespace playground::switch_runtime
