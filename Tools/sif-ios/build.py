#!/usr/bin/env python3
"""Compile and link SIF's engine for iOS arm64 (a compile check and a link worklist).

Runs on macOS with Xcode. Compiles every engine translation unit that the
Android build (Tools/sif-android/build.py) puts into libGame, with the
Android porting layer replaced by the iOS one (Engine/porting/iOS plus the
shared Engine/porting/FontRendering.cpp and FileDelete.cpp), with the
iPhoneOS SDK's clang against libc++.

Sources are compiled where they are in the tree: the shipped iOS app's
assert strings name them by their tree paths (Engine/source/...,
Engine/libs/spine-c/..., Projects/LoveLive/src/...), so unlike the Android
build nothing is staged.

The translation-unit list is the Android build's own: this script imports
Tools/sif-android/build.py, stages its jni/ tree into a temporary directory
and maps each staged source back to its tree path. jni/Android/* is dropped.

Every unit is compiled independently and the result (ok / failed, with
the first errors) is written to <out>/results.json and <out>/results.md.
Then FreeType and Chipmunk are built as static libraries (LIBRARIES) and
everything that compiled is linked as the shipped executable was linked
(link.py), in the shipped object order (link-order.txt), with the
third-party SDK frameworks from --sdk-dir; nothing is stubbed. Undefined
symbols, if any, grouped by subsystem and referencing object, are
reported in <out>/link/link-undefined.{md,json}. A separate
diagnostic link with -undefined dynamic_lookup goes to <out>/diagnostic/
and is not a build.

Choices (see the module constants):
  - -miphoneos-version-min=10.0, the shipped app's LC_VERSION_MIN_IPHONEOS.
    Current SDKs' libc++ warns ("no longer supported by libc++") below
    iOS 15; the warning is reported, not suppressed.
  - C: gnu99 (the 2013 Xcode project's GCC_C_LANGUAGE_STANDARD).
    C++/Objective-C++: gnu++98, the standard the NDK r11c Clang 3.8 that
    builds the Android libGame defaults to, against libc++.
  - Objective-C: manual reference counting (the old port is MRC).
  - The old Xcode project's prefix header is included before every unit,
    as Xcode does.
  - Defines: KLab's own ProductConfig.xcconfig (shipped in the genuine
    app bundle) plus DEBUG (see DEFINES); RTTI stays on (the shipped iOS
    binary carries typeinfo names for engine classes).
"""

import argparse
import concurrent.futures
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ENGINE = REPO / "Engine"
PORTING = ENGINE / "porting"
IOS = PORTING / "iOS"
DEFAULT_OUT = Path.home() / "sif-ios-build/out"

ARCH = "arm64"
MIN_IOS = "10.0"

# KLab's ProductConfig.xcconfig, found in the genuine app bundle:
#   GCC_PREPROCESSOR_DEFINITIONS = $(inherited) OPENGL2 FT2_BUILD_LIBRARY
#     ONLY_C PNG_ARM_NEON_OPT=0 SUBTHREAD_UNZIP=1 DEBUG_ASSERT_OFF
#     USE_EXTERNAL_SDK DEBUG_PRINT_OFF SEND_APPSFLYER_EVENT
#     USING_RECORD_LUA_PATH USE_LUA_HASH_CHECK GAME_LOVE_LIVE_GL
#   OTHER_CFLAGS = -DNS_BLOCK_ASSERTIONS=1
# plus DEBUG, which the shipped code shows comes from $(inherited) (the
# project level, not in the bundle): klb_assert is live in shipped
# (assertFunction + brk, assert_klb.h's DEBUG == 1 arm), and without DEBUG
# 849 functions that are identical with it stop being identical.
# Without DEBUG_MENU: the shipped iOS CKLBLuaLibDEBUG luaDBGSetCallback/
# SetMenu/RemoveMenu/RemoveAllMenu are the bodies with their
# `DEBUG_MENU && !__ANDROID__` blocks compiled out, and the shipped
# executable has no CKLBDebugResource typeinfo or string.
# Without LUA_DEBUG: shipped has no luaH_mainposition/luaH_isdummy.
# Without LUA_ANSI: shipped Lua converts numbers to integers with luaconf.h's
# LUA_IEEE754TRICK (add 2^52+2^51, store, reload the low word: lua_tointegerx,
# lua_tounsignedx, addk, luaH_next, luaH_getint, mainposition, countint),
# which LUA_ANSI turns off (fcvtzs).
# Most of these names are not tested by our sources (their objects are
# byte-identical with or without them); they are passed because KLab did.
DEFINES = ["-D" + d for d in (
    "OPENGL2", "FT2_BUILD_LIBRARY", "ONLY_C", "PNG_ARM_NEON_OPT=0",
    "SUBTHREAD_UNZIP=1", "DEBUG_ASSERT_OFF", "USE_EXTERNAL_SDK",
    "DEBUG_PRINT_OFF", "SEND_APPSFLYER_EVENT", "USING_RECORD_LUA_PATH",
    "USE_LUA_HASH_CHECK", "GAME_LOVE_LIVE_GL",
    "NS_BLOCK_ASSERTIONS=1",
    "DEBUG",
)]
COMMON = ["-arch", ARCH, f"-miphoneos-version-min={MIN_IOS}", "-Os",
          "-fvisibility=hidden", "-fno-objc-arc",
          ]
# Apple clang 15 and later predefine TARGET_OS_* (as if
# <TargetConditionals.h> were included); the Xcode 13.2.1 clang that built
# the shipped app did not, and does not know this flag. libpng 1.6.16 tests
# defined(TARGET_OS_MAC) to choose Classic Mac OS <fp.h> over <math.h>, so
# a newer compiler is given the older behaviour.
NO_TARGET_OS_MACROS = "-fno-define-target-os-macros"
LANG = {
    ".c":   ["-x", "c", "-std=gnu99"],
    ".m":   ["-x", "objective-c", "-std=gnu99"],
    ".cpp": ["-x", "c++", "-std=gnu++98", "-stdlib=libc++", "-fexceptions"],
    ".cc":  ["-x", "c++", "-std=gnu++98", "-stdlib=libc++", "-fexceptions"],
    ".mm":  ["-x", "objective-c++", "-std=gnu++98", "-stdlib=libc++",
             "-fexceptions"],
}

# Flags for single units.
UNIT_FLAGS = {
    # Tremolo's floor1.c has a file-static mergesort(); Apple's <stdlib.h>
    # declares the BSD mergesort(3) unless only ANSI C is asked for. How the
    # shipped iOS build resolved the clash is not known; this keeps the
    # source as it is.
    "Engine/libs/Tremolo-2013/floor1.c": ["-D_ANSI_SOURCE"],
}

# libpng 1.6.16 turns its ARM NEON filters on by itself when the compiler
# defines __ARM_NEON (pngpriv.h), and then needs arm/arm_init.c and
# arm/filter_neon_intrinsics.c. The shipped arm64 code has no NEON filters:
# not one ld3/ld4/st3/st4 instruction, which png_read_filter_row_sub4_neon
# and the other bpp 3/4 filters are made of. So the shipped build had them
# off; the build configuration says so (as libpng's --enable-arm-neon=no
# does), the source is unchanged.
LIBPNG_DIR = "Engine/libs/libpng-1.6.16/"
LIBPNG_FLAGS = ["-DPNG_ARM_NEON_OPT=0"]

# Static libraries the engine links on iOS, built here from the tree.
#
# FreeType: the shipped arm64 code carries the same FreeType module set as
# the Android library (truetype, cff, psnames, pshinter, raster1/raster5,
# sfnt, smooth/-lcd/-lcdv; no autofitter, no type1/cid/pcf/pfr/winfonts
# drivers) and the same ftrfork guess paths, so it is built from the same
# 2.4.4 tree and file list as Android (Engine/libs/libfreetype2/jni/Android.mk,
# whose include/ holds that module configuration). DARWIN_NO_CARBON: iOS has
# no Carbon, and the shipped code keeps the !FT_MACINTOSH resource-fork
# guessing ("/..namedfork/rsrc", "resource.frk/", ".AppleDouble/"). Its
# FT_New_Library stores version 2.4.4 into the 2.4.4 FT_LibraryRec layout.
# Unlike the engine, the shipped FreeType and Chipmunk code was compiled by
# an older compiler (constant moves are `orr wN, wzr, #imm` throughout
# them and nowhere in the engine; memset is called where clang 13 inlines
# it): both were prebuilt static libraries. Building them here with Xcode
# 13.2.1 is a stand-in that links, not their shipped code.
#
# Chipmunk: the shipped iOS app linked a prebuilt library compiled from
# /Users/xu-x/Desktop/Chipmunk2D-master/src (its assert __FILE__s), not from
# the 7.0.3 tree Android uses; its cpMessage is upstream's (it prints
# "\tFailed condition: %s" and "\tSource:%s:%d", which the tree's
# Android-adjusted cpMessage does not). Until that snapshot is identified,
# the tree's Chipmunk is compiled as Android compiles it (all of src/ but
# cpHastySpace.c, NDEBUG as in a release build).
FREETYPE_DIR = "Engine/libs/libfreetype2"
CHIPMUNK_DIR = "Engine/libs/Chipmunk2D-7.0.3"


def freetype_sources():
    mk = (REPO / FREETYPE_DIR / "jni/Android.mk").read_text()
    files = re.findall(r"\$\(SRC_PATH\)/(\S+\.c)", mk)
    return [f"{FREETYPE_DIR}/src/{f}" for f in dict.fromkeys(files)]


def chipmunk_sources():
    return sorted(p.relative_to(REPO).as_posix()
                  for p in (REPO / CHIPMUNK_DIR / "src").glob("*.c")
                  if p.name != "cpHastySpace.c")


LIBRARIES = {
    # name: (sources, flags)
    "freetype2": (freetype_sources, ["-std=gnu99", "-DFT2_BUILD_LIBRARY=1", "-DDARWIN_NO_CARBON",
                                     "-I", f"{FREETYPE_DIR}/include", "-I", f"{FREETYPE_DIR}/src"]),
    "chipmunk": (chipmunk_sources, ["-std=gnu99", "-DNDEBUG", "-I", f"{CHIPMUNK_DIR}/include"]),
}

# The iOS porting layer: the old 2013 port plus the porting files the
# Android build shares (it stages these two into jni/Android), and the old
# sample project's main.m: the shipped entry point (LC_MAIN) is exactly that
# main (autorelease pool, NSStringFromClass([AppDelegate class]),
# UIApplicationMain(argc, argv, nil, ...)). Where the shipped project kept
# its main.m is not known (it has no __FILE__ string).
IOS_SHARED = ["Engine/porting/FontRendering.cpp", "Engine/porting/FileDelete.cpp",
              "Engine/porting/iOS/Project/SampleProject/SampleProject/main.m"]

# Units of the Android list that the shipped iOS app did not build.
# CKLBAsyncFilecopy.cpp, CKLBLuaLibLANG.cpp and CKLBLuaLibRES.cpp: the
# shipped executable has none of their strings (the task name
# "UTIL_AsyncFilecopy", the Lua names LANG_addString ... LANG_useDB,
# RES_DumpAsset ... RES_DumpTaskList; all in the Android library) and no
# typeinfo for their classes, and its 84 static initializers are ours in the
# same order minus exactly the three these units add (each registers a task
# factory or Lua library from a file-scope object, so a compiled unit could
# not have been dead-stripped). The iOS project did not compile them.
# CKLBPathConv.cpp: the Android library's path converter core; the iOS app
# has its own (Engine/porting/iOS/CiOSPathConv.cpp): its fullpath tests the
# prefixed external path for absence first, the Android one for presence
# first, and neither text compiles to the other platform's shipped code.
IOS_EXCLUDE = {
               "Engine/source/Core/CKLBAsyncFilecopy.cpp",
               "Engine/source/Core/CKLBPathConv.cpp",
               "Engine/source/LuaLib/CKLBLuaLibLANG.cpp",
               "Engine/source/LuaLib/CKLBLuaLibRES.cpp"}
IOS_SOURCE_DIRS = [IOS, IOS / "include"]

# Libraries whose iOS copy is not the Android one: {Android tree dir: iOS
# tree dir}. Every C source of the iOS copy replaces the Android copy's
# units (in the Android copy's place in the list) and its directory replaces
# the Android one on the include path.
#
# Tremolo: the shipped iOS app was built from the Tremolo of the 2013 open
# source release (Engine/libs/Tremolo at fec28ec4, C only), not the Android
# Tremor revision the Android library uses: its codebook is the 0x68-byte
# ARM-ordered layout (dec_type at +0x14, decode tables through dec_type),
# vorbis_dsp_create/destroy call the out-of-line vorbis_dsp_init/clear, and
# compiled from that tree every paired Tremolo function is identical (none
# of codebook.c, dsp.c, info.c, floor0/1.c, mdct.c, res012.c, bitwise.c
# were with Tremor). Its treminfo.c takes the place of Tremor's info.c;
# Tremor's ivorbisfile_example.c (a command-line example with its own
# main(); "Input does not appear to be an Ogg bitstream.", "Bitstream is %d
# channel, %ldHz", "Encoded by: %s" are in the Android library but not in
# the iOS executable, whose main is main.m's) has no counterpart.
IOS_LIBRARY_COPIES = {"Engine/libs/Tremolo": "Engine/libs/Tremolo-2013"}


def ios_library_copies(engine):
    """The Android unit list with the libraries of IOS_LIBRARY_COPIES
    replaced by their iOS copies."""
    out, done = [], set()
    for u in engine:
        lib = next((d for d in IOS_LIBRARY_COPIES if u.startswith(d + "/")), None)
        if lib is None:
            out.append(u)
        elif lib not in done:
            done.add(lib)
            out.extend(sorted(p.relative_to(REPO).as_posix()
                              for p in (REPO / IOS_LIBRARY_COPIES[lib]).glob("*.c")))
    return out

# Old port sources the shipped app no longer has. CiOSAudio.mm and
# CiOSAudioManager.mm are the 2013 AudioQueue sound engine: the shipped
# executable imports no AudioQueue function, and its sound runs on
# KLBOpenSLNewEngine through AudioController (RemoteIO).
IOS_PORT_EXCLUDE = {"Engine/porting/iOS/CiOSAudio.mm",
                    "Engine/porting/iOS/CiOSAudioManager.mm",
                    # CiOSHttpStream (the old "http://" read stream) has no
                    # typeinfo, vtable or string in the shipped executable,
                    # nothing in the port refers to it, and it no longer
                    # compiles against the engine's IReadStream.
                    "Engine/porting/iOS/CiOSHttpStream.mm",
                    # NSData+Base64.m (the 2013 NSData(Base64) category): the
                    # shipped executable has no category named Base64 in
                    # __objc_catlist and none of its selectors
                    # (base64EncodedString, dataFromBase64String:); the app
                    # uses the system -base64EncodedStringWithOptions:.
                    "Engine/porting/iOS/NSData+Base64.m"}

# Directories under Engine/porting/iOS that are not part of the port as
# compiled here: the 2013 prebuilt curl (the shipped app links no curl)
# and the sample Xcode project (only its prefix header is used).
IOS_SKIP_DIRS = {"curl", "Project"}

# The old Xcode project's prefix header (GCC_PREFIX_HEADER), which Xcode
# includes before every source of the target: Availability.h, and UIKit and
# Foundation for Objective-C sources. The old port relies on it.
PREFIX_HEADER = "Engine/porting/iOS/Project/SampleProject/SampleProject/SampleProject-Prefix.pch"

# Where the shipped app was built: its assert strings carry __FILE__ as
# <this root>/Engine/... (sources and headers given to clang by absolute
# path, as Xcode does). Units are compiled by absolute path here too, with
# this tree's root mapped onto that one, so that __FILE__ strings match.
SHIPPED_ROOT = "/Users/buildserver/.jenkins/workspace/p-lovelive-build-ipa-product"

# Header directories passed with -iquote only: they hold Win32 stand-ins
# for system headers (Engine/porting/dirent.h, Engine/source/include/
# unistd.h) that must not replace <dirent.h> / <unistd.h>. The Android
# build gets the same effect by not staging those files.
IQUOTE_ONLY = {"Engine/porting", "Engine/source/include"}


def log(msg):
    print(f"[sif-ios] {msg}", flush=True)


def load_android_build():
    sys.dont_write_bytecode = True  # no __pycache__ in Tools/sif-android
    spec = importlib.util.spec_from_file_location(
        "sif_android_build", REPO / "Tools/sif-android/build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def android_units():
    """The Android libGame source list, as tree paths, without jni/Android."""
    ab = load_android_build()
    # Staged library path -> tree path. A library staged into another one's
    # directory (pugixml.cpp inside timelinefx/source) lists its files as
    # (tree path, staged name) pairs; the others keep their tree layout.
    libfiles = {}
    libdirs = []
    for name, src, what in ab.ENGINE_LIBS:
        if isinstance(what, list) and any(isinstance(i, tuple) for i in what):
            for item in what:
                if isinstance(item, tuple):
                    libfiles[f"{name}/{item[1]}"] = f"{src}/{item[0]}"
        libdirs.append((name, src))
    with tempfile.TemporaryDirectory() as tmp:
        jni = Path(tmp) / "jni"
        ab.stage_engine(jni, "x86_64")
        staged = ab.engine_sources(jni)
    engine, android = [], []
    for s in staged:
        top, rest = s.split("/", 1)
        if top == "Android":
            android.append(s)
        elif top == "source":
            engine.append(f"Engine/source/{rest}")
        elif top == "include":
            engine.append(f"Engine/include/{rest}")
        elif top == "UserTask":
            engine.append(f"Projects/LoveLive/src/{rest}")
        elif top == "libs":
            if rest in libfiles:
                engine.append(f"Engine/libs/{libfiles[rest]}")
                continue
            name, rest = rest.split("/", 1)
            engine.append(f"Engine/libs/{dict(libdirs)[name]}/{rest}")
        else:
            sys.exit(f"unmapped staged source {s}")
    return engine, android, ab


def ios_units():
    out = list(IOS_SHARED)
    for d in IOS_SOURCE_DIRS:
        for p in sorted(d.iterdir()):
            rel = p.relative_to(REPO).as_posix()
            if (p.is_file() and p.suffix in (".c", ".cpp", ".cc", ".m", ".mm")
                    and rel not in IOS_PORT_EXCLUDE):
                out.append(rel)
    return out


def header_dirs(root, keep=None):
    dirs = set()
    for r, ds, fs in os.walk(root):
        rel = Path(r).relative_to(REPO)
        ds[:] = sorted(d for d in ds if keep is None or keep(rel / d))
        if any(f.endswith((".h", ".hpp")) for f in fs):
            dirs.add(rel.as_posix())
    return dirs


def include_dirs(ab):
    """Every directory holding a header in the trees the build uses (the
    Android build's rule), with the libraries limited to what Android
    stages of them, plus the library include roots and the iOS port."""
    dirs = set()
    dirs |= header_dirs(ENGINE / "include")
    dirs |= header_dirs(ENGINE / "source")
    dirs |= header_dirs(REPO / "Projects/LoveLive/src")
    for name, src, what in ab.ENGINE_LIBS:
        base = ENGINE / "libs" / src
        if what == "all":
            dirs |= header_dirs(base)
        elif what == "headers":
            dirs |= header_dirs(base / "include")
        else:
            for item in what:
                if isinstance(item, tuple):
                    # libpng's pnglibconf.h: the upstream prebuilt, kept
                    # under config/x86_64-android (see its SIF_PROVENANCE).
                    s, _ = item
                    dirs.add((Path("Engine/libs") / src / s.format(abi="x86_64")).parent.as_posix())
                elif (base / item).is_dir():
                    dirs |= header_dirs(base / item)
                else:
                    dirs.add((Path("Engine/libs") / src).as_posix())
    for lib, copy in IOS_LIBRARY_COPIES.items():
        if any(d == lib or d.startswith(lib + "/") for d in dirs):
            dirs = {d for d in dirs if not (d == lib or d.startswith(lib + "/"))}
            dirs |= header_dirs(REPO / copy)
    dirs |= {"Engine/libs/spine-c/include", "Engine/libs/poly2tri-2012-04-07"}
    dirs.add("Engine/porting")
    dirs |= header_dirs(IOS, keep=lambda rel: rel.name not in IOS_SKIP_DIRS)
    iquote = sorted(d for d in dirs if d in IQUOTE_ONLY)
    normal = sorted(d for d in dirs if d not in IQUOTE_ONLY)
    return normal, iquote


def xcrun(*args):
    return subprocess.run(["xcrun", "--sdk", "iphoneos", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


ERROR_RE = re.compile(r"^(?P<file>[^:\n]+):(?P<line>\d+):(?P<col>\d+): (?P<kind>error|fatal error): (?P<msg>.*)$", re.M)
WARN_RE = re.compile(r"^[^:\n]+:\d+:\d+: warning: (?P<msg>.*)$", re.M)


def compile_one(cc, cxx, sdk, unit, out, incs, iquote):
    src = REPO / unit
    lang = LANG[src.suffix]
    compiler = cc if src.suffix in (".c", ".m") else cxx
    obj = out / "objects" / (unit + ".o")
    obj.parent.mkdir(parents=True, exist_ok=True)
    cmd = [compiler, *lang, "-isysroot", sdk, *COMMON, *DEFINES,
           *UNIT_FLAGS.get(unit, []), f"-fmacro-prefix-map={REPO}={SHIPPED_ROOT}",
           *(LIBPNG_FLAGS if unit.startswith(LIBPNG_DIR) else []),
           "-include", str(REPO / PREFIX_HEADER)]
    for d in iquote:
        cmd += ["-iquote", str(REPO / d)]
    for d in incs:
        cmd += ["-I", str(REPO / d)]
    cmd += ["-c", str(src), "-o", str(obj)]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    logf = out / "logs" / (unit + ".log")
    logf.parent.mkdir(parents=True, exist_ok=True)
    logf.write_text(" ".join(cmd) + "\n\n" + r.stderr)
    errors = [m.groupdict() for m in ERROR_RE.finditer(r.stderr)]
    warnings = [m.group("msg") for m in WARN_RE.finditer(r.stderr)]
    return {
        "unit": unit,
        "ok": r.returncode == 0,
        "errors": len(errors),
        "first_errors": [f"{e['file']}:{e['line']}: {e['msg']}" for e in errors[:5]],
        "warnings": len(warnings),
        "object": str(obj),
    }


def build_library(ex, cc, sdk, name, out):
    """Compile one of LIBRARIES into <out>/libs/lib<name>.a (libtool -static)."""
    sources, flags = LIBRARIES[name]
    objdir = out / "libs" / name
    objdir.mkdir(parents=True, exist_ok=True)

    def one(src):
        obj = objdir / (Path(src).stem + ".o")
        cmd = [cc, "-x", "c", "-isysroot", sdk, *COMMON, *flags, "-c", src, "-o", str(obj)]
        r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
        return src, obj, r.returncode == 0, " ".join(cmd) + "\n\n" + r.stderr

    results = list(ex.map(one, sources()))
    logf = out / "logs" / "libs" / f"{name}.log"
    logf.parent.mkdir(parents=True, exist_ok=True)
    logf.write_text("\n\n".join(t for _, _, _, t in results))
    failed = [s for s, _, ok, _ in results if not ok]
    lib = out / "libs" / f"lib{name}.a"
    if failed:
        return {"name": name, "ok": False, "failed": failed, "archive": None}
    subprocess.run([xcrun_path("libtool"), "-static", "-o", str(lib),
                    *[str(o) for _, o, _, _ in results]], check=True, capture_output=True)
    return {"name": name, "ok": True, "failed": [], "archive": str(lib),
            "sources": [s for s, _, _, _ in results]}


def xcrun_path(tool):
    return xcrun("--find", tool)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--cxx-std", default="gnu++98",
                    help="C++/Objective-C++ language standard (default gnu++98)")
    ap.add_argument("--only", help="compile only units whose path contains this")
    ap.add_argument("--cflags", default="",
                    help="extra compiler flags for every unit, for experiments "
                         "(e.g. \"-Oz\"; a later -O overrides -Os)")
    ap.add_argument("--list", action="store_true", help="print the units and exit")
    ap.add_argument("--no-link", action="store_true",
                    help="compile only; skip the libraries and the link")
    ap.add_argument("--frameworks-dir", type=Path,
                    help="a directory holding the third-party dynamic frameworks "
                         "(Backtrace, Backtrace_PLCrashReporter) to link against")
    ap.add_argument("--sdk-dir", type=Path,
                    help="a directory holding the third-party SDKs: the headers "
                         "the iOS port includes (passed to every unit with -F and "
                         "-I) and the frameworks the link takes (link.py "
                         "THIRD_PARTY_STATIC, and the Backtrace dynamic frameworks "
                         "unless --frameworks-dir is given)")
    a = ap.parse_args()

    engine, android, ab = android_units()
    engine = [u for u in ios_library_copies(engine) if u not in IOS_EXCLUDE]
    ios = ios_units()
    log(f"{len(engine)} engine units from the Android list "
        f"({len(android)} jni/Android units replaced, {len(IOS_EXCLUDE)} left out), "
        f"{len(ios)} iOS porting units")
    units = [("engine", u) for u in engine] + [("ios", u) for u in ios]
    if a.only:
        units = [(k, u) for k, u in units if a.only in u]
    for flags in LANG.values():
        flags[:] = [f"-std={a.cxx_std}" if f == "-std=gnu++98" else f for f in flags]
    COMMON.extend(a.cflags.split())
    if a.sdk_dir:
        sdk_dir = a.sdk_dir.expanduser().resolve()
        COMMON.extend(["-F", str(sdk_dir), "-I", str(sdk_dir)])
    if a.list:
        for k, u in units:
            print(k, u)
        return
    if sys.platform != "darwin":
        sys.exit("run this on macOS with Xcode (see Tools/sif-ios/remote.sh)")

    # xcrun follows DEVELOPER_DIR, so the Xcode 13.2.1 that built the shipped
    # app can be used from wherever it was expanded, without installing it.
    sdk = xcrun("--show-sdk-path")
    cc = xcrun("--find", "clang")
    cxx = xcrun("--find", "clang++")
    probe = subprocess.run([cc, NO_TARGET_OS_MACROS, "-E", "-x", "c", "/dev/null"],
                           capture_output=True)
    if probe.returncode == 0:
        COMMON.append(NO_TARGET_OS_MACROS)
    incs, iquote = include_dirs(ab)
    out = a.out.resolve()
    if out.exists() and not a.only:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(compile_one, cc, cxx, sdk, u, out, incs, iquote): (k, u)
                for k, u in units}
        results = []
        for f in concurrent.futures.as_completed(futs):
            k, u = futs[f]
            r = f.result()
            r["group"] = k
            results.append(r)
    order = {u: i for i, (_, u) in enumerate(units)}
    results.sort(key=lambda r: order[r["unit"]])

    info = {
        "sdk": sdk,
        "sdk_version": xcrun("--show-sdk-version"),
        "clang": subprocess.run([cxx, "--version"], capture_output=True,
                                text=True).stdout.splitlines()[0],
        "arch": ARCH, "min_ios": MIN_IOS,
        "flags": COMMON + DEFINES, "lang": LANG,
        "include_dirs": incs, "iquote_dirs": iquote,
        "results": results,
    }
    if not a.only and not a.no_link:
        info["libraries"], info["link"] = build_and_link(a, cc, cxx, sdk, out, results)
    (out / "results.json").write_text(json.dumps(info, indent=1) + "\n")
    lines = ["| unit | group | result | first error |", "|---|---|---|---|"]
    for r in results:
        first = r["first_errors"][0].replace("|", "\\|") if r["first_errors"] else ""
        lines.append(f"| {r['unit']} | {r['group']} | "
                     f"{'ok' if r['ok'] else 'FAIL (%d errors)' % r['errors']} | {first} |")
    (out / "results.md").write_text("\n".join(lines) + "\n")
    for g in ("engine", "ios"):
        rs = [r for r in results if r["group"] == g]
        log(f"{g}: {sum(r['ok'] for r in rs)}/{len(rs)} compile")
    log(f"results: {out / 'results.md'}")


def build_and_link(a, cc, cxx, sdk, out, results):
    """Build LIBRARIES, then link every object that compiled (the iOS port's
    first, then the engine's, each in list order) with them; see link.py."""
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        libs = [build_library(ex, cc, sdk, n, out) for n in LIBRARIES]
    for l in libs:
        log(f"library {l['name']}: " + ("ok" if l["ok"] else f"FAILED {l['failed']}"))
    objects = ([r for r in results if r["ok"] and r["group"] == "ios"]
               + [r for r in results if r["ok"] and r["group"] == "engine"])
    # The shipped object order (link-order.txt, derived from the comparer's
    # pairs by link_order.py); units it does not name keep their place at
    # the end, in the order above.
    order_file = HERE / "link-order.txt"
    if order_file.exists():
        rank = {u: i for i, u in enumerate(
            l.strip() for l in order_file.read_text().splitlines()
            if l.strip() and not l.startswith("#"))}
        objects.sort(key=lambda r: rank.get(r["unit"], len(rank)))
    objects = [r["object"] for r in objects]
    archives = [l["archive"] for l in libs if l["ok"]]
    spec = importlib.util.spec_from_file_location("sif_ios_link", HERE / "link.py")
    link = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(link)
    failed = [{"unit": r["unit"], "first_error": (r["first_errors"] or ["?"])[0]}
              for r in results if not r["ok"]]
    sdk_dir = a.sdk_dir.expanduser().resolve() if a.sdk_dir else None
    res = link.run(cxx, xcrun_path("c++filt"), sdk, ARCH, MIN_IOS, objects, archives, out,
                   frameworks_dir=(a.frameworks_dir.expanduser().resolve() if a.frameworks_dir
                                   else sdk_dir),
                   sdk_dir=sdk_dir, failed_units=failed, log=log)
    return libs, {"ok": res["ok"], "undefined": len(res["undefined"]),
                  "duplicates": len(res["duplicates"]),
                  "report": str(out / "link" / "link-undefined.md")}


if __name__ == "__main__":
    main()
