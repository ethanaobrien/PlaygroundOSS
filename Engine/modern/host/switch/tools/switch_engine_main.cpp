#include "Playground/Bootstrap/AssetBootstrap.h"
#include "Playground/Host/SwitchHost.h"
#include "Playground/Platform/BuildTargetConfig.h"
#include "Playground/Runtime/RuntimePlatform.h"
#include "Playground/Switch/SwitchNetwork.h"
#include "Playground/Switch/SwitchCrypto.h"
#include "Playground/Switch/SwitchStorage.h"
#include "Playground/Switch/SwitchAudioOutput.h"
#include "Playground/Switch/SwitchDiagnostics.h"
#include "Playground/Switch/SwitchSystem.h"

#include "CPFInterface.h"
#include "DatabasePlatform.h"
#include "NotificationManager.h"
#include "sqlite3.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <unordered_set>

namespace {

// The engine opens every database in writable storage read-write, even when
// the caller asked for read-only. Horizon gives a file opened for writing
// exclusively to that handle, so a second connection to a downloaded master
// database would fail. Keep read-only asset databases read-only. Game state
// under file://external/ relies on the upgrade (client_settings.db is opened
// "read-only" and then written), so it keeps the engine behaviour.
class SwitchDatabase final : public DatabasePlatform {
public:
  const char *resolve(const char *uri, int flags, bool,
                      bool &readOnly) override {
    const char *path =
        CPFInterface::getInstance().platform().getFullPath(uri, &readOnly);
    const bool asset = uri && (!std::strncmp(uri, "asset://", 8) ||
                               !std::strncmp(uri, "file://asset/", 13));
    if (asset && !(flags & (SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE)))
      readOnly = true;
    return path;
  }
  int sync(const char *, void *) override { return SQLITE_OK; }
  const char *error() const override {
    return "Database path could not be resolved";
  }
};
SwitchDatabase g_database;

struct EngineContext {
  playground::switch_runtime::SwitchStorage storage;
  std::filesystem::path developmentRoot{"sdmc:/switch/PlaygroundOSS-SIF"};
  std::filesystem::path archive;
  std::filesystem::path metadata;
  std::unique_ptr<playground::runtime::RuntimePlatform> platform;
  playground::switch_runtime::SwitchDiagnostics diagnostics;
  bool initialized{};
  bool paused{};
  bool foreground{true};
  bool romfs{};
  std::unordered_set<std::int64_t> widgetCapturedPointers;
};

bool readText(const std::filesystem::path &path, std::string &text) {
  std::ifstream input(path, std::ios::binary);
  if (!input)
    return false;
  text.assign(std::istreambuf_iterator<char>(input),
              std::istreambuf_iterator<char>());
  return input.good() || input.eof();
}

void fatal(const std::string &message) {
  std::fprintf(stderr, "Switch startup failed: %s\n", message.c_str());
  playground::switch_runtime::showApplicationMessage(
      "PlaygroundOSS could not start", message.c_str());
}

void releasePlatformResources(EngineContext &context) {
  context.diagnostics.stop();
  // Startup failures can bypass the engine's ordinary shutdownNetwork call.
  // Enforce the same lease boundary here before destroying the platform or
  // unmounting either filesystem.
  playground::switch_runtime::sharedSwitchNetwork().shutdownAndWait();
  CPFInterface::getInstance().setClientRequest(nullptr);
  CPFInterface::getInstance().setPlatformRequest(nullptr);
  context.platform.reset();
  playground::switch_runtime::shutdownCryptoService();
  std::fflush(nullptr);
  if (context.romfs) {
    playground::switch_runtime::shutdownRomFs();
    context.romfs = false;
  }
  context.storage.unmount();
}

bool prepareStorageAndAssets(EngineContext &context, PlaygroundSwitchHost *host,
                             std::filesystem::path &installRoot,
                             std::string &error) {
  const bool installed = playground::switch_runtime::isInstalledApplication();
  if (installed) {
    if (!context.storage.mountInstalledTitle(error))
      return false;
#if !defined(PLAYGROUND_SWITCH_BUNDLED_ASSETS)
    error = "Installed builds require AppAssets.zip in RomFS";
    return false;
#endif
  } else if (!context.storage.mountDevelopmentNro(context.developmentRoot,
                                                  error)) {
    return false;
  }

#if defined(PLAYGROUND_SWITCH_BUNDLED_ASSETS)
  if (!playground::switch_runtime::initializeRomFs()) {
    error = "RomFS could not be mounted";
    return false;
  }
  context.romfs = true;
  context.archive = "romfs:/AppAssets.zip";
  context.metadata = "romfs:/AppAssets.metadata";
#else
  if (context.archive.empty())
    context.archive = context.developmentRoot / "AppAssets.zip";
  if (context.metadata.empty())
    context.metadata = context.developmentRoot / "AppAssets.metadata";
#endif

  std::string metadataText;
  playground::bootstrap::AssetBundleMetadata metadata;
  if (!readText(context.metadata, metadataText)) {
    error = "AppAssets metadata is missing: " + context.metadata.string();
    return false;
  }
  if (!playground::bootstrap::parseAssetBundleMetadata(metadataText, metadata,
                                                       error))
    return false;

  playground::bootstrap::AssetBootstrapOptions options;
  options.archive = context.archive;
  options.cacheRoot = context.storage.roots().installContainer;
  options.metadata = std::move(metadata);
  options.hashFile = playground::switch_runtime::hashFileSha256;
  options.describeFileError = playground::switch_runtime::describeLastFileError;
  options.removeTree = [&context](const std::filesystem::path &path,
                                  std::string &removeError) {
    return context.storage.removeTree(path, removeError);
  };
  options.maximumEntries = options.metadata.entryCount;
  options.maximumExpandedBytes = options.metadata.expandedSize;
  unsigned lastLoggedPercent = 101;
  options.progress = [host, lastLoggedPercent](
                         std::uint64_t complete, std::uint64_t total,
                         const std::string &entry) mutable {
    const unsigned percent =
        total ? static_cast<unsigned>(complete * 100 / total) : 100;
    if (percent != lastLoggedPercent) {
      std::printf("Installing AppAssets: %u%% %s\n", percent, entry.c_str());
      lastLoggedPercent = percent;
    }
    return playgroundSwitchHostPresentBootstrapProgress(host, complete, total);
  };
  playground::bootstrap::AssetBootstrapResult result;
  if (!playground::bootstrap::prepareAssetBundle(options, result, error))
    return false;
  installRoot = result.installRoot;
  std::printf("AppAssets %s at %s\n",
              result.installed ? "installed" : "validated",
              installRoot.c_str());
  return true;
}

void setPaused(EngineContext &context, bool paused) {
  context.diagnostics.phase(paused ? 6 : 5);
  if (context.paused == paused)
    return;
  if (!context.initialized) {
    context.paused = paused;
    return;
  }
  CPFInterface &interface = CPFInterface::getInstance();
  if (paused) {
    interface.client().pauseGame(true);
    if (interface.platform().getAudioSystem())
      interface.platform().getAudioSystem()->onActivityPause();
    std::string error;
    if (!playground::switch_runtime::sharedSwitchNetwork().suspend(error))
      std::fprintf(stderr, "Switch suspend network failure: %s\n",
                   error.c_str());
  } else {
    std::string error;
    if (!playground::switch_runtime::sharedSwitchNetwork().resume(error))
      std::fprintf(stderr, "Switch network resume failed: %s\n", error.c_str());
    if (interface.platform().getAudioSystem())
      interface.platform().getAudioSystem()->onActivityResume();
    if (auto *notification = INotificationManager::getInstance())
      notification->onActivityResume();
    interface.client().pauseGame(false);
  }
  context.paused = paused;
}

bool onStart(void *opaque, PlaygroundSwitchHost *host) {
  auto &context = *static_cast<EngineContext *>(opaque);
  std::filesystem::path installRoot;
  std::string error;
  // Display something before first-launch asset extraction.
  if (!playgroundSwitchHostPresentBootstrapProgress(host, 0, 100))
    return false;
  if (!playground::switch_runtime::initializeCryptoService(error)) {
    fatal(error);
    releasePlatformResources(context);
    return false;
  }
  if (!prepareStorageAndAssets(context, host, installRoot, error)) {
    fatal(error);
    releasePlatformResources(context);
    return false;
  }
  const auto &roots = context.storage.roots();
  context.platform = std::make_unique<playground::runtime::RuntimePlatform>(
      installRoot.string(), roots.content.string(), roots.state.string(),
      playgroundSwitchHostGetGLProcAddress,
      playground::runtime::RuntimePlatform::StorageCommit{},
      playground::runtime::RuntimePlatform::StorageCommit{},
      playground::runtime::RuntimePlatform::PathMapper{},
      [&context](const std::filesystem::path &path,
                 std::string &removeError) {
        return context.storage.removeTree(path, removeError);
      },
      PLAYGROUND_APP_INTEGRITY_DATABASE_URI);
  CPFInterface &interface = CPFInterface::getInstance();
  interface.setPlatformRequest(context.platform.get());
  if (!playground::switch_runtime::installSqliteVfs() ||
      !registerDatabasePlatform(&g_database)) {
    fatal("SQLite database support registration failed");
    releasePlatformResources(context);
    return false;
  }
  context.diagnostics.start([] {
    std::string result = playground::switch_runtime::audioTimingProfile();
    playground::switch_runtime::NetworkMetrics metrics;
    if (playground::switch_runtime::sharedSwitchNetwork().tryMetrics(metrics)) {
      char text[192];
      std::snprintf(text, sizeof(text), "Network: completed=%llu bytes=%llu active=%u peak=%u\n",
          static_cast<unsigned long long>(metrics.transferCount),
          static_cast<unsigned long long>(metrics.bytesReceived),
          metrics.activeTransfers, metrics.peakActiveTransfers);
      result += text;
    } else result += "Network metrics busy\n";
    return result;
  });
  if (!context.platform->init()) {
    fatal("Platform initialization failed: " +
          context.platform->initializationError());
    context.platform->shutdownAudioSystem();
    releasePlatformResources(context);
    return false;
  }
  if (!GameSetup()) {
    fatal("Client setup failed");
    context.platform->shutdownAudioSystem();
    releasePlatformResources(context);
    return false;
  }
  int width = 0;
  int height = 0;
  playgroundSwitchHostGetPixelSize(host, &width, &height);
  IClientRequest &client = interface.client();
  client.setInitParam(0, nullptr);
  client.setScreenInfo(false, width, height);
  client.setFilePath(nullptr);
  context.initialized = client.initGame();
  if (!context.initialized) {
    fatal("The engine rejected the installed AppAssets generation");
    context.platform->shutdownAudioSystem();
    releasePlatformResources(context);
  }
  return context.initialized;
}

bool onFrame(void *opaque, PlaygroundSwitchHost *host, std::uint64_t deltaNs) {
  auto &context = *static_cast<EngineContext *>(opaque);
  if (!context.initialized || context.paused)
    return context.initialized;
  context.diagnostics.phase(1);
  context.platform->pumpPlatformEvents();
  const u32 deltaMs =
      static_cast<u32>(std::clamp<std::uint64_t>(deltaNs / 1000000, 1, 250));
  context.diagnostics.phase(2);
  if (!CPFInterface::getInstance().client().frameFlip(deltaMs))
    return false;
  context.diagnostics.phase(3);
  context.platform->renderWidgets();
  context.diagnostics.phase(4);
  playgroundSwitchHostSwapBuffers(host);
  context.diagnostics.frame();
  context.diagnostics.phase(5);
  if (context.platform->quitRequested())
    playgroundSwitchHostRequestQuit(host);
  return true;
}

void onStop(void *opaque, PlaygroundSwitchHost *) {
  auto &context = *static_cast<EngineContext *>(opaque);
  context.diagnostics.phase(7);
  if (context.initialized) {
    CPFInterface::getInstance().client().finishGame(true);
    context.initialized = false;
  }
  if (context.platform)
    context.platform->shutdownAudioSystem();
  // releasePlatformResources drains transfer leases and performs the single
  // final storage unmount.
  releasePlatformResources(context);
}

void onPointer(void *opaque, PlaygroundSwitchHost *, std::int64_t id,
               PlaygroundSwitchPointerPhase phase, float x, float y) {
  auto &context = *static_cast<EngineContext *>(opaque);
  if (!context.initialized || context.paused)
    return;
  if (phase == PLAYGROUND_SWITCH_POINTER_DOWN) {
    if (context.platform->handleWidgetPointerDown(x, y)) {
      context.widgetCapturedPointers.insert(id);
      return;
    }
  } else if (context.widgetCapturedPointers.count(id)) {
    if (phase == PLAYGROUND_SWITCH_POINTER_UP ||
        phase == PLAYGROUND_SWITCH_POINTER_CANCEL)
      context.widgetCapturedPointers.erase(id);
    return;
  }
  const IClientRequest::INPUT_TYPE type =
      phase == PLAYGROUND_SWITCH_POINTER_DOWN   ? IClientRequest::I_CLICK
      : phase == PLAYGROUND_SWITCH_POINTER_MOVE ? IClientRequest::I_DRAG
      : phase == PLAYGROUND_SWITCH_POINTER_UP   ? IClientRequest::I_RELEASE
                                                : IClientRequest::I_CANCEL;
  CPFInterface::getInstance().client().inputPoint(
      static_cast<int>(id), type, static_cast<int>(x), static_cast<int>(y));
}

void onButtons(void *opaque, PlaygroundSwitchHost *host, std::uint64_t pressed,
               std::uint64_t, std::uint64_t) {
  auto &context = *static_cast<EngineContext *>(opaque);
  if (!context.initialized || context.paused)
    return;
  if (pressed & PLAYGROUND_SWITCH_BUTTON_B)
    CPFInterface::getInstance().client().inputDeviceKey(
        IClientRequest::KEY_BACK, IClientRequest::KEYEVENT_CLICK);
  if (pressed & PLAYGROUND_SWITCH_BUTTON_PLUS)
    playgroundSwitchHostRequestQuit(host);
}

void onVisibility(void *opaque, PlaygroundSwitchHost *,
                  PlaygroundSwitchVisibility visibility) {
  auto &context = *static_cast<EngineContext *>(opaque);
  context.foreground = visibility == PLAYGROUND_SWITCH_VISIBILITY_FOREGROUND;
  setPaused(context, visibility != PLAYGROUND_SWITCH_VISIBILITY_FOREGROUND);
}

void onResume(void *opaque, PlaygroundSwitchHost *) {
  auto &context = *static_cast<EngineContext *>(opaque);
  if (context.foreground)
    setPaused(context, false);
}

void onPerformanceMode(void *, PlaygroundSwitchHost *, int mode) {
  std::printf("Switch performance mode changed: %d\n", mode);
}

void onResize(void *opaque, PlaygroundSwitchHost *, int width, int height) {
  auto &context = *static_cast<EngineContext *>(opaque);
  if (!context.initialized)
    return;
  auto &client = CPFInterface::getInstance().client();
  client.setScreenInfo(false, width, height);
  client.resetViewport();
}

} // namespace

int main(int argc, char **argv) {
  EngineContext context;
  for (int index = 1; index < argc; ++index) {
    if (!std::strcmp(argv[index], "--storage-root") && index + 1 < argc)
      context.developmentRoot = argv[++index];
    else if (!std::strcmp(argv[index], "--asset-archive") && index + 1 < argc)
      context.archive = argv[++index];
    else if (!std::strcmp(argv[index], "--asset-metadata") && index + 1 < argc)
      context.metadata = argv[++index];
    else {
      std::fprintf(stderr,
                   "usage: %s [--storage-root sdmc:/path] "
                   "[--asset-archive path] [--asset-metadata path]\n",
                   argv[0]);
      return 64;
    }
  }

  PlaygroundSwitchHostConfig config = playgroundSwitchHostDefaultConfig();
  PlaygroundSwitchHostCallbacks callbacks{};
  callbacks.onStart = onStart;
  callbacks.onFrame = onFrame;
  callbacks.onStop = onStop;
  callbacks.onVisibility = onVisibility;
  callbacks.onResume = onResume;
  callbacks.onResize = onResize;
  callbacks.onPerformanceMode = onPerformanceMode;
  callbacks.onPointer = onPointer;
  callbacks.onButtons = onButtons;
  const int result = playgroundSwitchHostRun(&config, &callbacks, &context);
  if (result == 2 || result == 3 || result == 5 || result == 6) {
    const char *error = playgroundSwitchHostLastError();
    playground::switch_runtime::showApplicationMessage(
        "PlaygroundOSS platform failure",
        error ? error : "The Switch host stopped after a platform failure");
  }
  return result;
}
