# Nintendo Switch/libnx port

The Switch port ships as an installed application title (NSP). It bundles the
original `AppAssets.zip` unchanged in RomFS, extracts it into an ordinary SD
card directory, and packages with an audited least-privilege NACP/NPDM. A
homebrew NRO build exists for development only.

## Product and development modes

The installed title has a stable application ID, a launch-selected user, and an
immutable RomFS. All writable storage is on the SD card under
`sdmc:/switch/PlaygroundOSS/users/<account uid>/{state,cache}`. Horizon
SaveData/CacheStorage are not used: their journaled metadata operations cost
~160-330 ms each on hardware, which made extracting tens of thousands of
downloaded files take hours.

The NRO uses `sdmc:/switch/PlaygroundOSS-SIF/{state,cache}`, announces
development mode, and cannot exercise account selection, installed-title
capabilities, or HOME-menu lifecycle.

## Storage model

| Root | Backing storage | Contents |
| --- | --- | --- |
| `install` | `cache/application` | Extracted `AppAssets.zip` |
| `content` | `cache/content` | Downloaded packages, temporary downloads, other reproducible assets |
| `state` | `state` | Credentials, device identity, preferences, cookies, writable databases |

Engine URI semantics:

- `file://install/` is the active, read-only extracted generation;
- `asset://` and `file://asset/` prefer a downloaded content override and
  otherwise read the install generation;
- `file://external/` is presented as one app-private filesystem: reads see the
  state layer first, then content; ordinary new downloads go to content;
  enumeration merges both layers, rename preserves the source
  layer, and deletion removes every layer so a stale lower copy cannot reappear;
- `file://state/` is private per-user state.

Ownership is never inferred from filename, extension, path depth, caller, or
game identity. Traversal, absolute, drive-qualified, backslash, and control
character paths are rejected.

### Bundled asset bootstrap

On first launch or archive upgrade the bootstrap streams the RomFS archive into
the fixed `.staging` directory, validates every entry (no absolute paths, `..`,
symlinks, invalid UTF-8, duplicate names, CRC failures, or size overflow),
checks the build-generated size/SHA-256 metadata and required-file set
(including `start.lua`), then renames it to a directory named by the full
64-character archive SHA-256. That name is the active-generation selector, so
there is no mutable pointer to tear. The previous generation survives until the
new one is published; abandoned staging and superseded generations are removed
afterwards.

SQLite opens databases by absolute `sdmc:/` paths through a small VFS
(`installSqliteVfs` in `SwitchStorage.cpp`) registered before the engine's
encrypted VFS wraps the default; the stock Unix VFS treats `sdmc:/...` as a
relative path. Horizon gives a file opened for writing exclusively to one
handle, so the host's `DatabasePlatform` keeps read-only `asset://` requests
read-only (the engine otherwise opens every downloaded database read-write;
`file://external/` state keeps that upgrade because the game writes through
"read-only" handles).
Existence checks use `fsFsGetEntryType`, because newlib `stat()` opens the
file and fails while SQLite holds it for writing.

The cookie jar (process-wide libcurl engine) lives in per-user state and is
flushed only when the cookie set changes, plus on suspend/shutdown. The
key/value state store fails closed if both generations are unreadable rather
than inventing a new device identity.

### Font loading

`Engine/porting/FontRendering.cpp` keeps each font file's bytes resident and
opens FreeType memory faces. File-backed faces re-read the font with many small
seeks on every label update, which is very slow when file I/O is a Horizon IPC.

## Account, lifecycle, and network

The NACP requests user selection at launch; the runtime uses only that
account's SD directory. Cancellation, invalid user, and mount failure fail
closed.
Changing user requires relaunching the title.

Applet messages arrive through libnx hooks. Pause order: cancel active
pointers, `pauseGame(true)`, `IAudioSystem::onActivityPause()`, stop rendering
and cancel transfers. Resume order: reacquire network/graphics/
controller/audio, resume audio, `INotificationManager::onActivityResume()`,
`pauseGame(false)`. On HOME the network layer waits up to ten seconds for
cancelled curl workers to finish. Final shutdown drains every transfer lease
before cookie flush, curl cleanup, and unmount.

The game's `reboot()` (`finishGame` then `initGame` in-process) shuts the
network down with a separate draining flag, so it can initialize again without
a HOME resume; only real suspension requires `resume()`.

The host owns a NIFM request (its result is checked, not just its submission)
and an explicit `SocketInitConfig`. Each transfer logs queue/DNS/connect/
first-byte/total time, bytes, and throughput. Downloads stream to a temporary
content file and are published without exposing a partial final file.

Input: handheld uses the touch screen. Docked shows a controller cursor (left
stick/D-pad to move, A for touch, B for Android Back, Plus to exit). Pointers
are cancelled on focus loss, dock/undock, and controller disconnect. The
software keyboard opens only when a text control is selected.

## Prerequisites

devkitPro Switch toolchain with libnx and portlibs for EGL/GLES2, curl, libpng,
zlib, mbedTLS, and SQLite; `DEVKITPRO` set (normally `/opt/devkitpro`); CMake
3.24+, Ninja, Python 3.

External inputs that are never committed:

- the original `AppAssets.zip`;
- a 256x256 JPEG application icon (installed title only);
- a user-provided hacBrewPack binary and keyset (NSP pack step only; never read
  by CMake or copied into the stage).

To take the archive from the community APK without unpacking it:

```sh
unzip -p /path/lovelive-community.apk assets/AppAssets.zip > /external/AppAssets.zip
```

## Development NRO

```sh
export DEVKITPRO=/opt/devkitpro
cmake --preset switch-release \
  -DPLAYGROUND_APP_ASSETS_ZIP=/absolute/path/AppAssets.zip \
  -DPLAYGROUND_APP_INTEGRITY_DATABASE_URI=asset://db/unit/unit.db_
cmake --build --preset switch-release --target \
  playground-switch-engine-nro playground-switch-engine-npdm-audit \
  playground-switch-engine-nacp-audit
```

Output: `out/build/switch-release/Engine/modern/host/switch/playground-switch-engine-nro.nro`.
Copy it to `sdmc:/switch/PlaygroundOSS-SIF/PlaygroundOSS-SIF.nro` and launch
from the Homebrew Menu. For an NRO built without bundled RomFS, put
`AppAssets.zip` in that directory and generate its metadata:

```sh
python3 scripts/generate_appassets_metadata.py /path/AppAssets.zip \
  /path/to/sdmc/switch/PlaygroundOSS-SIF/AppAssets.metadata
```

`PLAYGROUND_APP_INTEGRITY_DATABASE_URI` belongs to the application protocol;
the engine default is empty and Switch code does not name any game database.

## Installed-title package

Configure with the icon as well, then build the audited stage:

```sh
cmake --preset switch-release \
  -DPLAYGROUND_APP_ASSETS_ZIP=/absolute/path/AppAssets.zip \
  -DPLAYGROUND_APP_INTEGRITY_DATABASE_URI=asset://db/unit/unit.db_ \
  -DPLAYGROUND_SWITCH_ICON_JPEG=/absolute/path/icon-256x256.jpg
cmake --build --preset switch-release --target \
  playground-switch-package-stage playground-switch-engine-npdm-audit \
  playground-switch-engine-nacp-audit
```

The deterministic stage is `out/build/switch-release/Engine/modern/host/switch/package-stage/`
(`exefs/main`, `exefs/main.npdm`, `control/control.nacp`,
`control/icon_AmericanEnglish.dat`, `romfs/AppAssets.zip`,
`romfs/AppAssets.metadata`, `package-manifest.json`). The manifest records the
size and SHA-256 of every input; rebuilding from identical inputs reproduces it.

The default title ID is `0x0100F59153491000` (`PLAYGROUND_SWITCH_TITLE_ID`).
The NACP declares no SaveData or CacheStorage.

The NPDM audit derives the exact service and SVC set from the linked ELF and
rejects wildcard services, service hosting, excess filesystem permissions, and
wrong title-ID ranges. The filesystem mask is `0x200001` (application info plus
SD card). Installed processes need `nvdrv` (not the
applet-only `nvdrv:a`), `csrng`, and `set:sys`; the audit checks these.

Pack the NSP:

```sh
python3 scripts/package_switch_nsp.py \
  --stage out/build/switch-release/Engine/modern/host/switch/package-stage \
  --keys /secure/path/prod.keys \
  --hacbrewpack /path/to/hacBrewPack \
  --output out/package/switch
```

The script verifies the stage against `package-manifest.json`, rejects symlinks
and undeclared files, runs hacBrewPack on a disposable copy (older versions
modify the NACP in place), checks for a three-NCA PFS0 (Program, Control, Meta),
and atomically publishes `<titleid>.nsp`. Install it with a normal title
installer and launch from the HOME menu so Horizon performs user selection.
Optionally verify the NSP and its NCAs with `hactool --verify`.

Production contains no emulator-specific workarounds (e.g. for old yuzu's
malformed FS IPC). Physical hardware is the authority.

## Diagnostics

- `-DPLAYGROUND_SWITCH_FILE_DIAGNOSTICS=ON` adds a bounded SD log under
  `sdmc:/switch/PlaygroundOSS/logs/` (rotating `runtime-*.log` samples and
  captured `engine-*.log` stderr). Never ship it.
- NRO mode keeps stdio on the Homebrew Menu/nxlink console.

## Host-side validation

On a Linux build (`cmake --preset linux-release && cmake --build --preset linux-release`):

```sh
ctest --test-dir out/build/linux-release   # bootstrap, package tools, state store, cookies, path policy
"out/build/linux-release/Engine/modern/runtime/playground-database-native-probe" /tmp/new-db-native-probe
```

The scratch directory must not exist beforehand.

Network lifecycle (soft restart, lease drain, suspension) against test-only SDK
stubs:

```sh
g++ -std=c++17 -pthread -Wall -Wextra \
  -I Engine/modern/runtime/switch/tools/network_test_sdk \
  -I Engine/modern/runtime/switch/include \
  Engine/modern/runtime/switch/src/SwitchNetwork.cpp \
  Engine/modern/runtime/switch/tools/switch_network_lifecycle_probe.cpp \
  -o /tmp/pg-network-lifecycle-probe && /tmp/pg-network-lifecycle-probe
```
