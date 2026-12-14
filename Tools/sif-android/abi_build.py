#!/usr/bin/env python3
"""Compile libGame's units for one of the other shipped Android ABIs.

  abi_build.py --abi {x86,arm64-v8a,armeabi-v7a} [--out DIR] [-j N] [--only TEXT]
               [--cflags "..."] [--keep-debug]

The shipped APK carries libGame.so for x86_64 (built exactly by build.py),
x86, arm64-v8a and armeabi-v7a, all from the same commit with the same NDK
r11c clang 3.8. This script compiles every libGame unit for one of the
other three ABIs, one object per unit, for abi_compare.py. It does not link.

How a compile command is made: the tree is staged exactly as build.py does,
the NDK's own ndk-build prints (dry run, -n) the x86_64 command of every
unit, and each command is rewritten for the ABI with the table ABIS below
(target triple, GCC toolchain, platform headers, optimisation level, stack
protector, architecture flags, defines). Everything else (include
directories, defines, language flags) is the x86_64 command unchanged.
build.py and its x86_64 output are not touched.

Output (OUT = $SIF_ABI_OUT, else <--out>/abi/<abi>):
  OUT/objects/<unit>.o    one object per unit, symbols and relocations kept
                          (DWARF stripped unless --keep-debug, to save disk)
  OUT/units.json          units in link order with their compile commands
  OUT/errors.log          units that did not compile (if any)
"""

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import build  # noqa: E402  (build.py next to this file: staging and the NDK path)

# ---------------------------------------------------------------------------
# Per-ABI flags. Each entry rewrites the x86_64 ndk-build command.
#
#   triple, toolchain, arch   -target, -gcc-toolchain, platforms/<plat>/<arch>
#   platform                  platform headers (APP_PLATFORM)
#   opt, ssp                  replace -O2 and -fstack-protector-strong
#   arch_flags                inserted after -target (where ndk-build puts
#                             its TARGET_CFLAGS for the ABI)
#   local_flags               appended after the module's LOCAL_CFLAGS
#                             (so they win over the defaults, as in an
#                             Android.mk)
#   fit_flags                 appended after local_flags: flags chosen
#                             because they fit the shipped code, not from
#                             build evidence (armeabi-v7a only)
#   defines                   (old, new) replacements in the command
#   asm                       extra assembler sources, linked after the units
#
# Evidence (see ABI-COMPARE.md and ~/work/sif-tools/BRIEF-fn.md):
#  x86:        NDK defaults (-O2 -fstack-protector-strong) with android-9
#              headers (shipped gl2ext.h lacks PVRTC2 defines that
#              android-21 has). Proven: many functions byte-identical.
#  arm64-v8a:  -O3 and plain -fstack-protector (one guard load per return,
#              no -strong arrays protection). Proven the same way.
#  armeabi-v7a: the 2013 Android.mk arm branch (LOCAL_ARM_MODE := arm,
#              LOCAL_ARM_NEON := true, -D_ARM_ASSEM_ and the Tremolo .s
#              files, LOCAL_CFLAGS below), then fit_flags. NOT pinned: the
#              shipped code is ARMv6 code (the `mcr p15, 0, rX, c7, c10, 5`
#              barrier, uxtb but almost no movw/movt/ubfx, VFP), which clang
#              3.8 never emits for armv7-a/cortex-a8. fit_flags is the best
#              fit found with abi_compare.py on source/UISystem (1456 of 1564
#              functions identical, against 407 without it); the real
#              command line that produced it is unknown. On the same
#              measure -O3 beats -O2 and -fstack-protector beats -strong.
#              See ABI-COMPARE.md.
NDK_ARM_2013 = ["-O3", "-mcpu=cortex-a8", "-mfloat-abi=softfp", "-fPIC",
                "-march=armv7-a", "-ffunction-sections", "-funwind-tables",
                "-fstack-protector", "-fno-short-enums"]
ABIS = {
    "x86": dict(
        triple="i686-none-linux-android", toolchain="x86-4.9", arch="arch-x86",
        platform="android-9", opt="-O2", ssp="-fstack-protector-strong",
        arch_flags=[], local_flags=[], defines=[], asm=[]),
    "arm64-v8a": dict(
        triple="aarch64-none-linux-android", toolchain="aarch64-linux-android-4.9",
        arch="arch-arm64", platform="android-21", opt="-O3", ssp="-fstack-protector",
        # libpng's NEON filters off: AArch64 clang defines __ARM_NEON, which
        # makes pngpriv.h call png_init_filter_functions_neon, but the shipped
        # png_read_filter_row installs only the C filters (and the build has
        # no arm/*.c libpng sources to provide the NEON ones).
        arch_flags=[], local_flags=["-DPNG_ARM_NEON_OPT=0"], defines=[], asm=[]),
    "armeabi-v7a": dict(
        triple="armv7-none-linux-androideabi", toolchain="arm-linux-androideabi-4.9",
        arch="arch-arm", platform="android-9", opt="-O3", ssp="-fstack-protector",
        # ndk-build's armeabi-v7a TARGET_CFLAGS (arm mode: no -mthumb);
        # -fno-integrated-as is the NDK r11c default for arm.
        arch_flags=["-march=armv7-a", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16",
                    "-marm", "-fno-integrated-as"],
        # LOCAL_CFLAGS of the 2013 arm branch, then LOCAL_ARM_NEON.
        local_flags=NDK_ARM_2013 + ["-mfpu=neon"],
        fit_flags=["-mcpu=arm1136jf-s", "-mfpu=vfp"],
        defines=[("-DONLY_C", "-D_ARM_ASSEM_")],
        asm=["libs/Tremolo/bitwiseARM.s", "libs/Tremolo/dpen.s",
             "libs/Tremolo/floor1ARM.s", "libs/Tremolo/mdctARM.s"]),
}
# x86_64 is accepted too (the command unchanged), to check abi_compare.py
# against a target our build already matches almost everywhere.
ABIS["x86_64"] = dict(
    triple="x86_64-none-linux-android", toolchain="x86_64-4.9", arch="arch-x86_64",
    platform="android-21", opt="-O2", ssp="-fstack-protector-strong",
    arch_flags=[], local_flags=[], defines=[], asm=[])

X86_64 = ABIS["x86_64"]

# Units that do not compile with an ABI's platform headers, and the platform
# used for them instead. UNPROVEN, only so the unit can be compared:
# CKLBDbgCommunicator.cpp uses errno/EAGAIN without <errno.h>, which only
# android-21's <sys/socket.h> chain provides (android-9 .. android-19 fail),
# although x86 shows other android-9 evidence (gl2ext.h). See ABI-COMPARE.md.
UNIT_PLATFORM = {
    ("x86", "Android/CKLBDbgCommunicator.cpp"): "android-21",
    ("armeabi-v7a", "Android/CKLBDbgCommunicator.cpp"): "android-21",
}


def log(msg):
    print(f"[abi-build] {msg}", flush=True)


def default_out(out, abi):
    env = os.environ.get("SIF_ABI_OUT")
    return Path(env).expanduser().resolve() if env else (out / "abi" / abi).resolve()


def stage(out, abi):
    """Stage the project as build.py does; return (game dir, units, STL overlay)."""
    st = out / "abi" / f"stage-{abi}"
    if st.exists():
        shutil.rmtree(st)
    game = st / "game"
    jni = game / "jni"
    # Staged with build.py's x86_64 layout: the only ABI-dependent file is
    # libpng's pnglibconf.h, of which the tree has only the x86-64 one.
    build.stage_engine(jni, "x86_64")
    shutil.copy2(build.HERE / "mk/Android.mk", jni / "Android.mk")
    shutil.copy2(build.HERE / "mk/Application.mk", jni / "Application.mk")
    srcs = build.write_sources_mk(jni)
    overlay = build.darwin_stlport_overlay(st / "stl-overlay")
    return game, srcs, overlay


def x86_64_commands(ndk, game, overlay):
    """unit -> argv of its x86_64 compile command, from an ndk-build dry run."""
    r = subprocess.run([str(ndk / "ndk-build"), "-n", "-C", str(game), "V=1",
                        "APP_ABI=x86_64", f"NDK_MODULE_PATH={overlay}"],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit("ndk-build -n failed:\n" + r.stderr[-3000:])
    cmds = {}
    for line in r.stdout.splitlines():
        if "/clang" not in line or " -c " not in line or "objs/Game/" not in line:
            continue
        a = shlex.split(line)
        src = a[a.index("-c") + 1]
        cmds[src[len("jni/"):]] = a
    return cmds


def rewrite(argv, spec, obj, extra):
    """The x86_64 argv rewritten for spec, writing obj."""
    out, skip = [], False
    tc64 = f"/toolchains/{X86_64['toolchain']}/"
    plat64 = f"/platforms/{X86_64['platform']}/{X86_64['arch']}/"
    for i, x in enumerate(argv):
        if skip:
            skip = False
            continue
        if x == "-MF":
            skip = True
            continue
        if x in ("-MMD", "-MP"):
            continue
        if x == X86_64["triple"]:
            x = spec["triple"]
        elif tc64 in x:
            x = x.replace(tc64, f"/toolchains/{spec['toolchain']}/")
        elif plat64 in x:
            x = x.replace(plat64, f"/platforms/{spec['platform']}/{spec['arch']}/")
        elif x == "-fstack-protector-strong":
            x = spec["ssp"]
        elif x == "-O2":
            x = spec["opt"]
        else:
            for old, new in spec["defines"]:
                if x == old:
                    x = new
        if i > 0 and argv[i - 1] == "-o":
            x = str(obj)
        out.append(x)
        if x == spec["triple"]:
            out.extend(spec["arch_flags"])
        if x == "-fvisibility=hidden":
            out.extend(spec["local_flags"] + spec.get("fit_flags", []))
    return out + extra


def asm_command(ndk, spec, src, obj, extra):
    cc = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/clang"
    tc = ndk / f"toolchains/{spec['toolchain']}/prebuilt/linux-x86_64"
    return ([str(cc), "-gcc-toolchain", str(tc), "-target", spec["triple"]]
            + spec["arch_flags"] + spec["local_flags"] + spec.get("fit_flags", []) + extra
            + ["-c", src, "-o", str(obj)])


def objcopy(ndk, spec):
    tc = ndk / f"toolchains/{spec['toolchain']}/prebuilt/linux-x86_64/bin"
    found = sorted(tc.glob("*-objcopy"))
    return found[0] if found else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="\n".join(__doc__.splitlines()[2:4]))
    ap.add_argument("--abi", required=True, choices=sorted(ABIS))
    ap.add_argument("--ndk", type=Path, default=build.DEFAULT_NDK)
    ap.add_argument("--out", type=Path, default=build.DEFAULT_OUT,
                    help="base directory (objects go to $SIF_ABI_OUT or <out>/abi/<abi>)")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--only", default=None, help="units whose path contains TEXT")
    ap.add_argument("--cflags", default="", help="extra flags appended to every command")
    ap.add_argument("--keep-debug", action="store_true", help="keep DWARF in the objects")
    a = ap.parse_args()

    ndk = a.ndk.expanduser().resolve()
    spec = ABIS[a.abi]
    base = a.out.expanduser().resolve()
    dest = default_out(base, a.abi)
    objdir = dest / "objects"
    extra = shlex.split(a.cflags)

    game, srcs, overlay = stage(base, a.abi)
    cmds = x86_64_commands(ndk, game, overlay)
    missing = [s for s in srcs if s not in cmds]
    if missing:
        sys.exit("no ndk-build command for: " + ", ".join(missing[:5]))
    units = [(s, "c") for s in srcs] + [(s, "asm") for s in spec["asm"]]
    if a.only:
        units = [u for u in units if a.only in u[0]]
    if objdir.exists() and not a.only:
        shutil.rmtree(objdir)
    oc = objcopy(ndk, spec)

    def one(u):
        src, kind = u
        obj = objdir / (os.path.splitext(src)[0] + ".o")
        obj.parent.mkdir(parents=True, exist_ok=True)
        if kind == "asm":
            shutil.copy2(build.LIBS / "Tremolo" / Path(src).name, game / "jni" / src)
            argv = asm_command(ndk, spec, "jni/" + src, obj, extra)
        else:
            sp = spec
            if (a.abi, src) in UNIT_PLATFORM:
                sp = dict(spec, platform=UNIT_PLATFORM[(a.abi, src)])
            argv = rewrite(cmds[src], sp, obj, extra)
        r = subprocess.run(argv, cwd=game, capture_output=True, text=True)
        if r.returncode == 0 and oc and not a.keep_debug:
            subprocess.run([str(oc), "--strip-debug", str(obj)], check=True)
        return src, kind, obj, argv, r

    log(f"{a.abi}: {len(units)} units -> {objdir}")
    done, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        for src, kind, obj, argv, r in ex.map(one, units):
            if r.returncode:
                errors.append(f"== {src}\n{' '.join(argv)}\n{r.stderr[-4000:]}\n")
                continue
            done.append({"unit": src, "kind": kind,
                         "object": str(obj.relative_to(objdir)),
                         "command": " ".join(shlex.quote(x) for x in argv)})
    dest.mkdir(parents=True, exist_ok=True)
    uj = dest / "units.json"
    if a.only and uj.exists():
        # a partial rebuild: keep the other units' entries, in link order
        new = {d["unit"]: d for d in done}
        old = {d["unit"]: d for d in json.loads(uj.read_text())["units"]}
        old.update(new)
        rank = {u: i for i, (u, _) in enumerate(
            [(s, "c") for s in srcs] + [(s, "asm") for s in spec["asm"]])}
        done = sorted(old.values(), key=lambda d: rank.get(d["unit"], len(rank)))
    info = {"abi": a.abi, "flags": spec, "extra_cflags": extra, "units": done}
    uj.write_text(json.dumps(info, indent=1) + "\n")
    el = dest / "errors.log"
    if errors:
        el.write_text("\n".join(errors))
        log(f"{len(errors)} units failed: see {el}")
    elif el.exists():
        el.unlink()
    log(f"{len(done)} objects in {objdir}")


if __name__ == "__main__":
    main()
