# PlaygroundOSS modernization

Build and run commands for every target are in [BuildAndRun.md](BuildAndRun.md).
Console ports have their own guides: [SwitchPort.md](SwitchPort.md) and
[WiiUPort.md](WiiUPort.md).

The `mostly-exact` branch at commit `c67d46e` is the protected compatibility
reference. Modern work happens on `modernization`. Build-system and platform
changes must not modify files on the reference branch; a change that crosses an
observable engine boundary needs a focused comparison against it.

## Structure

The root CMake project defines one target-platform vocabulary (Android,
Windows, Linux, macOS, Emscripten, Nintendo Switch, Wii U). It builds a portable
platform contract (`Engine/modern/platform`), a shared runtime implementing
`IPlatformRequest` (`Engine/modern/runtime`), and per-platform hosts
(`Engine/modern/host/{sdl,web,switch,wiiu}`) that drive the original
`GameSetup`, `initGame`, `frameFlip`, and `finishGame` lifecycle.

| Platform | Modern status |
| --- | --- |
| Linux, Windows | Complete engine on SDL3 (GLES2 / ANGLE) |
| Emscripten | Complete threaded engine on SDL3/WebGL with OPFS storage |
| Nintendo Switch | Complete libnx installed-title port |
| Wii U | GX2/WUHB port in progress |
| macOS | SDL3 host and platform contract only; engine adapter not connected |
| Android | Portable contract cross-build only; the reconstructed JNI runtime is not yet behind CMake |

`playground-engine-link-probe` and `playground-sdl-engine` link every engine
object with whole-archive semantics: the Lua API libraries register through
static constructors and would otherwise be discarded as unreferenced archive
members.

## Storage contract

Every host exposes the same typed roots instead of guessing ownership from
filenames, extensions, callers, or path shape:

- the install root holds immutable application assets and is only read;
- `file://state/` is durable user state;
- `file://external/` overlays durable state on re-downloadable content:
  ordinary new downloads go to content, and a writable database open copies the
  object up into state;
- `asset://` checks the downloaded content override first, then the install
  root. Shipped encrypted reads use the reconstructed `CDecryptBaseClass` with
  the same virtual-path key as Android.

Downloads are written to trailing-underscore temporary files and atomically
published; virtual paths are resolved on both sides of that rename so a
downloaded asset immediately overrides its install-root counterpart.

## Desktop platform distinctions

- Store purchases/restoration and rewarded ads report the engine's normal
  failure callbacks; no billing or ad provider exists.
- Web controls open the system browser; movie textures use FFmpeg directly.
- Location and motion are opt-in values from `PLAYGROUND_LOCATION` and
  `PLAYGROUND_MOTION`; they do not fabricate sensors.
- Notifications use `notify-send` on Linux (when installed) and an SDL message
  box on Windows. The remote token is a stable local identifier, not a push
  registration.
