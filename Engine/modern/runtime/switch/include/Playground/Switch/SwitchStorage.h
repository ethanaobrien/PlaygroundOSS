#ifndef PLAYGROUND_SWITCH_STORAGE_H
#define PLAYGROUND_SWITCH_STORAGE_H

#include <filesystem>
#include <string>

namespace playground::switch_runtime {

struct StorageRoots {
  std::filesystem::path state;
  std::filesystem::path cache;
  std::filesystem::path installContainer;
  std::filesystem::path content;
};

std::string describeLastFileError();

// Existence check that never opens the file. newlib stat() on fsdev opens the
// file to read its size, which fails while SQLite holds it open for writing.
bool pathExists(const std::string &path);

// All engine storage lives in an ordinary SD card directory. Horizon
// SaveData/CacheStorage are not used: their journaled metadata operations are
// far too slow for the game's tens of thousands of downloaded files.
class SwitchStorage {
public:
  SwitchStorage() = default;
  ~SwitchStorage() { unmount(); }
  SwitchStorage(const SwitchStorage &) = delete;
  SwitchStorage &operator=(const SwitchStorage &) = delete;

  // Installed titles keep one directory per preselected account below
  // sdmc:/switch/PlaygroundOSS/users/.
  bool mountInstalledTitle(std::string &error);
  bool mountDevelopmentNro(const std::filesystem::path &explicitSdRoot,
                           std::string &error);
  bool removeTree(const std::filesystem::path &path, std::string &error);
  void unmount();
  const StorageRoots &roots() const { return m_roots; }
  bool mounted() const { return m_mounted; }

private:
  bool mountRoot(const std::filesystem::path &root, std::string &error);
  StorageRoots m_roots;
  bool m_mounted{};
  bool m_accountReady{};
};

bool hashFileSha256(const std::filesystem::path &, std::string &digest,
                    std::string &error);

// Register a SQLite VFS that keeps libnx device paths ("sdmc:/...") absolute.
// Must run before the engine's encrypted VFS wraps the default VFS.
bool installSqliteVfs();

} // namespace playground::switch_runtime

#endif
