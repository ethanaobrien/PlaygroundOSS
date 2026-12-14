#!/usr/bin/env python3
"""Build SIF's Android native libraries from this tree with NDK r11c.

Stages a shipped-shaped ndk-build project (jni/source, jni/libs, jni/Android,
jni/UserTask, ...) outside the repository, builds the GCC 4.9 static
libraries (curl, FreeType, Chipmunk) as their own ndk-build projects, then
builds libGame.so and libjniproxy.so with Clang 3.8.

The shipped libraries were built with the macOS-hosted NDK r11c: their
STLport/gabi++ assert strings name /Volumes/Android/buildbot/.../build-19795,
and the macOS NDK's prebuilt libstlport_static.a differs in code from the
Linux NDK's (build-17981). So the game project imports cxx-stl/stlport from
an overlay holding the macOS NDK's copy (fetched once, checked by sha256).

Everything is compiled by the NDK's own ndk-build, so compile and link flags
are the NDK's release recipe plus what the makefiles in mk/ add. Nothing here
is tuned to make a comparison pass; this script only reproduces the build.

Outputs (under --out):
  stage/            the staged projects (regenerated every run)
  <abi>/libGame.so, <abi>/libjniproxy.so            stripped, as shipped
  <abi>/unstripped/libGame.so, ...                  with symbols and DWARF
  <abi>/objects/                                    libGame's object files
  <abi>/build.json                                  inputs, hashes, versions
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ENGINE = REPO / "Engine"
PROJECT = REPO / "Projects" / "LoveLive"
LIBS = ENGINE / "libs"
DEFAULT_NDK = Path.home() / ".gradle/caches/sif-engine/android-ndk-r11c"
DEFAULT_OUT = Path.home() / "work/sif-build"

# The macOS-hosted NDK r11c, for its prebuilt STLport (see the module docstring).
DARWIN_NDK_URL = "https://dl.google.com/android/repository/android-ndk-r11c-darwin-x86_64.zip"
DARWIN_NDK_SHA256 = "fe2f8986074717240df45f03e93a4436dac2040dc12fecee4853953d584424b3"
DARWIN_NDK_ZIP = Path.home() / ".gradle/caches/sif-engine/android-ndk-r11c-darwin-x86_64.zip"
# stlport/Android.mk includes ../gabi++/sources.mk, so both come from the zip.
STL_IN_ZIP = "android-ndk-r11c/sources/"
STL_DIRS = ("cxx-stl/stlport/", "cxx-stl/gabi++/")

# Engine sources that the Android build does not compile (the OSS build.py
# removed the same files before running ndk-build).
ENGINE_EXCLUDE = {
    "source/Core/CKLBStream.cpp",
    "source/Rendering/FontSystem.cpp",
    "source/Scripting/CKLBScriptEnv_forCSharp.cpp",
    "source/Scripting/ExportListC_Likefunction.cpp",
    "source/UnitSystem/UnitCompiler/serverCompiler.cpp",
    "source/UnitSystem/CKLBUnitDefinitionServer.cpp",
    "source/Core/OSSencryptFile.cpp",
    "source/HTTP/CKLBNetAPIBasic.cpp",
    # An empty Win32 stand-in. Under r11c the sysroot is an -isystem
    # directory, which every -I directory precedes, so staged it would
    # replace the system <unistd.h>.
    "source/include/unistd.h",
}

# jni/libs/<name>: (source dir under Engine/libs, what to stage).
# "all" stages the directory as it is; a list stages only those paths
# (relative to the source dir); "headers" stages only headers.
# The staged name is the directory name the shipped build used where the
# binary leaks it (spine-c, timelinefx); otherwise the tree's own name.
ENGINE_LIBS = [
    ("Chipmunk2D", "Chipmunk2D-7.0.3", "headers"),
    ("JSonParser", "JSonParser", "all"),
    ("SQLite", "SQLite", "all"),
    ("Tremolo", "Tremolo", "all"),
    ("curl", "curl-7.60.0", ["include"]),
    ("libfreetype2", "libfreetype2", ["include"]),
    ("libjpeg", "libjpeg-9a", "all"),
    ("libpng", "libpng-1.6.16", [
        "png.c", "pngerror.c", "pngget.c", "pngmem.c", "pngpread.c",
        "pngread.c", "pngrio.c", "pngrtran.c", "pngrutil.c", "pngset.c",
        "pngtrans.c", "pngwio.c", "pngwrite.c", "pngwtran.c", "pngwutil.c",
        "png.h", "pngconf.h", "pngdebug.h", "pnginfo.h", "pngpriv.h",
        "pngstruct.h", ("config/{abi}-android/pnglibconf.h", "pnglibconf.h"),
    ]),
    ("lua", "lua", "all"),
    ("minizip", "minizip", "all"),
    ("msgpack-0.5.7", "msgpack-c-0.5.7", ["include", "src"]),
    ("poly2tri", "poly2tri-2012-04-07", ["poly2tri"]),
    ("timelinefx/source", "pugixml-1.2", [
        ("src/pugixml.cpp", "pugixml.cpp"), ("include/pugixml.hpp", "pugixml.hpp"),
        ("include/pugiconfig.hpp", "pugiconfig.hpp"),
    ]),
    ("sha1", "sha1", "all"),
    ("spine-c", "spine-c", ["include", "src"]),
    ("timelinefx", "timelinefx", ["source"]),
    ("utf8_converter", "utf8_converter", "all"),
]

ENGINE_CFLAGS = [
    "-DDEBUG", "-DLUA_ANSI", "-DIOAPI_NO_64",
    "-DDEBUG_NULLTASK", "-DDEBUG_MENU", "-DONLY_C",
    # Lua's own debug switch: the shipped ltable.c ends with the LUA_DEBUG-only
    # luaH_mainposition and luaH_isdummy (unreferenced, after luaH_getn).
    "-DLUA_DEBUG",
    # USE_GLES2 in the OSS Android.mk; the shipped module links GLESv2.
    "-DOPENGL2",
    # Only JNIEXPORT entry points and yajl's YAJL_API are dynamic symbols in
    # the shipped module; the GCC libraries and stlport keep theirs.
    "-fvisibility=hidden",
]
# DT_NEEDED order of the shipped libGame.so: GLESv1_CM dl z OpenSLES GLESv2,
# then c m stdc++ from the NDK. The static libraries' relative order is the
# order of their code in the shipped .text: curl, FreeType, Chipmunk. All three
# come before the shared libraries: gold numbers symbol names in the order it
# first reads them and lays out .dynsym in hash-table order of those numbers,
# so FreeType's and Chipmunk's names must precede the platform libraries' (the
# shipped _edata, __bss_start and _end are the last .dynsym entries, and the
# key of the LIBC version name is 445 names later than with the libraries in
# between).
ENGINE_LDLIBS = ["-lcurl", "-lfreetype2", "-lchipmunk",
                 "-lGLESv1_CM", "-ldl", "-lz", "-lOpenSLES", "-lGLESv2"]
ENGINE_LDFLAGS = ["-Wl,--build-id=none"]

SOURCE_SUFFIXES = (".c", ".cpp", ".cc")
HEADER_SUFFIXES = (".h", ".hpp", ".inc")


def log(msg):
    print(f"[sif-build] {msg}", flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_tree(src, dst, keep=None):
    """Copy a tree; keep(path) filters files. Always C-locale sorted walk."""
    for root, dirs, files in os.walk(src):
        dirs.sort()
        rel = Path(root).relative_to(src)
        for name in sorted(files):
            p = Path(root) / name
            if keep is not None and not keep(p):
                continue
            out = dst / rel / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out)


def is_header(p):
    return p.suffix in HEADER_SUFFIXES


def stage_engine(jni, abi):
    """Lay out the libGame/libjniproxy project's jni/ directory."""
    copy_tree(ENGINE / "include", jni / "include")
    copy_tree(ENGINE / "source", jni / "source",
              keep=lambda p: str(p.relative_to(ENGINE)) not in ENGINE_EXCLUDE)
    copy_tree(PROJECT / "src", jni / "UserTask")
    android = ENGINE / "porting/Android/jni"
    copy_tree(android / "Android", jni / "Android")
    for name in ("FontRendering.cpp", "FontRendering.h",
                 "FileDelete.cpp", "FileDelete.h"):
        shutil.copy2(ENGINE / "porting" / name, jni / "Android" / name)
    copy_tree(android / "proxy", jni / "proxy")

    for name, src_name, what in ENGINE_LIBS:
        src = LIBS / src_name
        dst = jni / "libs" / name
        if what == "all":
            copy_tree(src, dst, keep=lambda p: p.suffix != ".s")
        elif what == "headers":
            copy_tree(src / "include", dst / "include", keep=is_header)
        else:
            for item in what:
                if isinstance(item, tuple):
                    s, d = item
                    s = src / s.format(abi=abi)
                    (dst / d).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(s, dst / d)
                elif (src / item).is_dir():
                    copy_tree(src / item, dst / item)
                else:
                    dst.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src / item, dst / item)


def engine_sources(jni):
    """Sources of the libGame module, in link order.

    The order is a depth-first walk of jni/ in C-locale order over the
    shipped build's source directories, which is what its `find` produced
    on a file system that lists directories in that order. Like that
    `find`, only *.c and *.cpp files are sources: poly2tri's .cc files are
    compiled where an engine source includes them.
    """
    roots = ["include", "libs", "source", "custom", "Android", "UserTask"]
    out = []
    for r in roots:
        base = jni / r
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for name in sorted(files):
                p = Path(root) / name
                rel = p.relative_to(jni).as_posix()
                if p.suffix in (".c", ".cpp"):
                    out.append(rel)
    included = included_sources(jni, out)
    out = [s for s in out if s not in included]
    return apply_link_order(out)


LINK_ORDER = HERE / "link-order.txt"


def apply_link_order(srcs):
    """The order of link-order.txt, when present.

    The shipped build listed its sources with `find`, in the directory order
    of the file system it ran on, which no sort reproduces. link-order.txt
    records that order as recovered from the shipped .text (see
    derive_link_order.py). Sources it does not name keep their walk order
    after the listed ones.
    """
    if not LINK_ORDER.exists():
        return srcs
    listed = [l.strip() for l in LINK_ORDER.read_text().splitlines()
              if l.strip() and not l.lstrip().startswith("#")]
    known = set(srcs)
    unknown = [l for l in listed if l not in known]
    if unknown:
        sys.exit(f"{LINK_ORDER.name} names sources that are not built: "
                 + ", ".join(unknown[:10]))
    if len(set(listed)) != len(listed):
        sys.exit(f"{LINK_ORDER.name} names a source twice")
    rest = [s for s in srcs if s not in set(listed)]
    for s in rest:
        log(f"not in {LINK_ORDER.name}, linked last: {s}")
    return listed + rest


INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+\.cpp)"', re.M)


def included_sources(jni, srcs):
    """C++ sources another source #includes (a unit merged into another).

    They are compiled only as part of the unit including them.
    OPEN QUESTION: a `find`-globbed build would also compile these on their
    own, so the shipped tree must have named or placed them differently.
    """
    found = set()
    for s in srcs:
        p = jni / s
        if p.suffix != ".cpp":
            continue
        for inc in INCLUDE_RE.findall(p.read_text(errors="replace")):
            target = (p.parent / inc).resolve()
            if target.is_file():
                found.add(target.relative_to(jni.resolve()).as_posix())
    return found


# Include roots the vendored libraries name their headers from
# (#include "spine/Animation.h"), which hold no header themselves.
EXTRA_INCLUDE_DIRS = ["jni/libs/spine-c/include", "jni/libs/poly2tri"]


def include_dirs(jni):
    """Every directory holding a header (the OSS Android.mk rule, widened
    to .hpp), plus the library include roots above."""
    dirs = set(EXTRA_INCLUDE_DIRS)
    for root, _, files in os.walk(jni):
        if any(f.endswith((".h", ".hpp")) for f in files):
            dirs.add(Path(root).relative_to(jni.parent).as_posix())
    return sorted(dirs)


def write_sources_mk(jni):
    srcs = engine_sources(jni)
    incs = include_dirs(jni)
    lines = ["# Generated by Tools/sif-android/build.py; do not edit.", ""]

    def var(name, values):
        lines.append(f"{name} := \\")
        for v in values:
            lines.append(f"\t{v} \\")
        lines.append("")

    var("SIF_SRC_FILES", srcs)
    var("SIF_C_INCLUDES", incs)
    var("SIF_CFLAGS", ENGINE_CFLAGS)
    var("SIF_LDLIBS", ENGINE_LDLIBS)
    var("SIF_LDFLAGS", ENGINE_LDFLAGS)
    (jni / "sif-sources.mk").write_text("\n".join(lines))
    return srcs


def darwin_stlport_overlay(dst):
    """Extract the macOS NDK's cxx-stl/{stlport,gabi++} into dst/cxx-stl and
    return dst, for use as NDK_MODULE_PATH (searched before $NDK/sources)."""
    import urllib.request
    import zipfile
    if not DARWIN_NDK_ZIP.exists() or sha256(DARWIN_NDK_ZIP) != DARWIN_NDK_SHA256:
        log(f"fetching {DARWIN_NDK_URL}")
        tmp = DARWIN_NDK_ZIP.with_suffix(".part")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(DARWIN_NDK_URL, tmp)
        if sha256(tmp) != DARWIN_NDK_SHA256:
            tmp.unlink()
            sys.exit(f"{DARWIN_NDK_URL}: sha256 mismatch")
        tmp.replace(DARWIN_NDK_ZIP)
    with zipfile.ZipFile(DARWIN_NDK_ZIP) as z:
        for m in z.infolist():
            rel = m.filename[len(STL_IN_ZIP):]
            if (m.is_dir() or not m.filename.startswith(STL_IN_ZIP)
                    or not rel.startswith(STL_DIRS)):
                continue
            out = dst / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(m) as fi, open(out, "wb") as fo:
                shutil.copyfileobj(fi, fo)
    return dst


def ndk_build(ndk, project, jobs, args, logfile):
    cmd = [str(ndk / "ndk-build"), "-k", "-C", str(project), f"-j{jobs}",
           "V=1"] + args
    log(f"ndk-build in {project} ({' '.join(args)})")
    with open(logfile, "w") as f:
        f.write(" ".join(cmd) + "\n")
        f.flush()
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        tail = Path(logfile).read_text().splitlines()[-40:]
        print("\n".join(tail))
        sys.exit(f"ndk-build failed; full log: {logfile}")


def build_gcc_libs(ndk, stage, abi, jobs, prebuilt):
    app = HERE / "mk/gcc-Application.mk"
    common = [f"APP_ABI={abi}", f"NDK_APPLICATION_MK={app}"]
    prebuilt.mkdir(parents=True, exist_ok=True)

    # FreeType: its own jni/Android.mk, sources named jni/../src/...
    ft = stage / "libfreetype2"
    copy_tree(LIBS / "libfreetype2", ft,
              keep=lambda p: "obj" not in p.relative_to(LIBS / "libfreetype2").parts)
    ndk_build(ndk, ft, jobs, common + ["APP_MODULES=freetype2_static"],
              stage / "freetype2.log")
    shutil.copy2(ft / f"obj/local/{abi}/libfreetype2.a", prebuilt)

    # Chipmunk: run from Chipmunk2D/android with LOCAL_PATH := .
    cm = stage / "Chipmunk2D"
    copy_tree(LIBS / "Chipmunk2D-7.0.3/src", cm / "src")
    copy_tree(LIBS / "Chipmunk2D-7.0.3/include", cm / "include")
    (cm / "android/jni").mkdir(parents=True)
    shutil.copy2(HERE / "mk/chipmunk/Android.mk", cm / "android/jni/Android.mk")
    ndk_build(ndk, cm / "android", jobs, common + ["APP_MODULES=chipmunk"],
              stage / "chipmunk.log")
    shutil.copy2(cm / f"android/obj/local/{abi}/libchipmunk.a", prebuilt)

    # curl
    cu = stage / "curl"
    copy_tree(LIBS / "curl-7.60.0", cu,
              keep=lambda p: p.relative_to(LIBS / "curl-7.60.0").parts[0]
              in ("lib", "include", "config"))
    (cu / "jni").mkdir()
    shutil.copy2(HERE / "mk/curl/Android.mk", cu / "jni/Android.mk")
    ndk_build(ndk, cu, jobs, common + ["APP_MODULES=curl"], stage / "curl.log")
    shutil.copy2(cu / f"obj/local/{abi}/libcurl.a", prebuilt)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--abi", default="x86_64")
    ap.add_argument("--ndk", type=Path, default=DEFAULT_NDK)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--stage-only", action="store_true",
                    help="lay out the projects without building")
    a = ap.parse_args()

    ndk = a.ndk.resolve()
    if not (ndk / "ndk-build").exists():
        sys.exit(f"no ndk-build in {ndk}")
    out = a.out.resolve()
    stage = out / "stage" / a.abi
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    game = stage / "game"
    jni = game / "jni"
    log(f"staging {jni}")
    stage_engine(jni, a.abi)
    shutil.copy2(HERE / "mk/Android.mk", jni / "Android.mk")
    shutil.copy2(HERE / "mk/Application.mk", jni / "Application.mk")
    srcs = write_sources_mk(jni)
    log(f"libGame: {len(srcs)} sources")
    if a.stage_only:
        return

    build_gcc_libs(ndk, stage / "gcc", a.abi, a.jobs, game / "prebuilt" / a.abi)
    overlay = darwin_stlport_overlay(stage / "stl-overlay")
    ndk_build(ndk, game, a.jobs, [f"APP_ABI={a.abi}", f"NDK_MODULE_PATH={overlay}"],
              stage / "game.log")

    dest = out / a.abi
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "unstripped").mkdir(parents=True)
    for lib in ("libGame.so", "libjniproxy.so"):
        shutil.copy2(game / f"libs/{a.abi}/{lib}", dest / lib)
        shutil.copy2(game / f"obj/local/{a.abi}/{lib}", dest / "unstripped" / lib)
    shutil.copytree(game / f"obj/local/{a.abi}/objs/Game", dest / "objects")

    rev = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"],
                           capture_output=True, text=True).stdout.strip() != ""
    info = {
        "abi": a.abi,
        "repo_revision": rev,
        "repo_dirty": dirty,
        "ndk": str(ndk),
        "ndk_revision": (ndk / "source.properties").read_text().strip(),
        "stlport": f"{DARWIN_NDK_URL} sha256 {DARWIN_NDK_SHA256}",
        "libGame_sources": len(srcs),
        "outputs": {lib: sha256(dest / lib)
                    for lib in ("libGame.so", "libjniproxy.so")},
    }
    (dest / "build.json").write_text(json.dumps(info, indent=2) + "\n")
    for lib, h in info["outputs"].items():
        log(f"{dest / lib}  sha256 {h}")


if __name__ == "__main__":
    main()
