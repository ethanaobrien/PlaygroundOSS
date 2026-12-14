"""The link step of Tools/sif-ios/build.py, modelled on the shipped executable.

The shipped LoveLive 9.11 arm64 executable (Xcode 13.2.1, ld64-711) is a
PIE MH_EXECUTE with LC_MAIN, LC_VERSION_MIN_IPHONEOS 10.0 / SDK 15.2, one
LC_RPATH @executable_path/Frameworks, and 39 dylib load commands. Their
order (ld64 keeps the order in which libraries are first named) is copied
into SHIPPED_DYLIBS below; its middle part is the 2013 SampleProject's
"Link Binary With Libraries" phase (libz, StoreKit, CoreMedia,
AVFoundation, MediaPlayer, Security, Foundation, CoreFoundation, CoreAudio,
AudioToolbox, OpenGLES, QuartzCore, UIKit, CoreGraphics) with libcurl.a
removed and the newer frameworks added around it. Frameworks that the app
links but never imports from (iAd, Social, Accounts, GameKit, CoreData)
show that -dead_strip_dylibs was not used.

The link is run as Xcode runs it, through the clang driver, but in two
steps: `clang++ -###` gives the ld64 command line, which is then run
without -demangle so that the undefined-symbol report carries mangled
names (demangled here with c++filt).

Three links are run:
  1. the build link, with the shipped flags (<out>/link/LoveLive);
  2. the same without -dead_strip: with dead stripping ld64 reports only
     what live code references, and while the app shell does not compile
     almost nothing is live, so this one gives the full worklist;
  3. a diagnostic link with `-undefined dynamic_lookup` (and without
     -dead_strip), only to see what fails next and how large the result
     is; its output is labelled "diagnostic, not a build" and is never the
     build result.

Nothing is stubbed. Undefined symbols are reported, grouped by subsystem
and by the object that references them, into <out>/link/link-undefined.md
and .json, together with the units that do not compile (whose references
the link cannot see yet).
"""

import json
import re
import shlex
import subprocess
from collections import defaultdict
from pathlib import Path

# (kind, name, weak): the shipped load commands, in order. "lib" entries
# are -l names. Third-party dynamic frameworks are marked "thirdparty":
# they are not part of the tree and are left out unless a directory holding
# them is given (--frameworks-dir).
SHIPPED_DYLIBS = [
    ("framework", "CoreMotion", False),
    ("framework", "UserNotifications", True),
    ("framework", "CoreLocation", False),
    ("framework", "MessageUI", False),
    ("framework", "WebKit", False),
    ("thirdparty", "Backtrace_PLCrashReporter", False),
    ("lib", "z", False),
    ("lib", "c++", False),
    ("framework", "SafariServices", True),
    ("framework", "AdSupport", True),
    ("framework", "iAd", False),
    ("framework", "SystemConfiguration", False),
    ("framework", "MobileCoreServices", False),
    ("framework", "CFNetwork", False),
    ("framework", "Social", True),
    ("framework", "Accounts", True),
    ("framework", "StoreKit", False),
    ("framework", "CoreMedia", False),
    ("framework", "AVFoundation", False),
    ("framework", "MediaPlayer", False),
    ("framework", "Security", False),
    ("framework", "Foundation", False),
    ("framework", "CoreFoundation", False),
    ("framework", "CoreAudio", False),
    ("framework", "AudioToolbox", False),
    ("framework", "OpenGLES", False),
    ("framework", "QuartzCore", False),
    ("framework", "UIKit", False),
    ("framework", "CoreGraphics", False),
    ("thirdparty", "Backtrace", False),
    ("framework", "GameKit", False),
    ("framework", "CoreTelephony", False),
    ("framework", "JavaScriptCore", False),
    ("framework", "AppTrackingTransparency", True),
    ("framework", "CoreData", False),
    ("lib", "objc", False),
    ("lib", "System", False),
    ("framework", "CoreVideo", False),
    ("lib", "sqlite3", False),
]

# Linker flags with evidence in the shipped file (see the module docstring
# and ~/work/agents/ios3/notes/link-facts.md): PIE and LC_MAIN are ld64's
# defaults for an iOS 10 executable. -dead_strip: of each Chipmunk object
# only the functions the engine calls survive, e.g. cpSpace.o keeps the
# cpSpaceAddShape/AddBody/Remove* assertion strings but not those of
# cpSpaceAddConstraint or cpSpaceSetIterations, and cpShape.o keeps
# cpShapeSetFriction's but not cpShapeSetElasticity's; without dead
# stripping a whole object's code and strings would be kept. -ObjC is what
# the Google Mobile Ads / Firebase static frameworks require (their own
# messages ask for it). -fobjc-link-runtime is what Xcode passes when
# Objective-C is linked.
LINK_FLAGS = [
    "-dead_strip", "-ObjC", "-fobjc-link-runtime",
    "-Xlinker", "-rpath", "-Xlinker", "@executable_path/Frameworks",
]

# Third-party static frameworks linked into the shipped executable, in the
# order their code sits in the shipped __text (ld64 lays out archive members
# by the archive's place on the command line; measured with compare.py over
# their members: AppsFlyer from 0x1001ca470, Protobuf 0x1001f7b1c,
# GoogleDataTransport 0x100236974, GoogleAppMeasurement 0x1002460e8,
# FirebaseCore 0x1002f08c0, FirebaseAnalytics 0x1002f8298, GoogleUtilities
# 0x1002fbc08, FirebaseMessaging 0x10030ac28, nanopb 0x10031a76c,
# FirebaseInstanceID 0x10031cfb0, FirebaseCoreDiagnostics 0x10032fdf8,
# GoogleMobileAds 0x100331a24, PromisesObjC 0x1004af0b4,
# FirebaseInstallations 0x1004b6eb0, UserMessagingPlatform 0x1004c3098,
# GoogleAppMeasurementIdentitySupport 0x1004c8efc). Each is
# <sdk-dir>/<name>.framework (arm64 slice); versions and sources are in
# README.md. The versions were chosen by comparing every candidate's
# functions with the shipped ones (compare.py): Firebase 7.2.0's prebuilt
# zip for FirebaseCore/CoreDiagnostics/Installations/InstanceID/Messaging,
# GoogleDataTransport 8.0.1 and Protobuf; Firebase 8.9.1's zip for
# FirebaseAnalytics/GoogleAppMeasurement(+IdentitySupport) 8.9.1 and
# GoogleUtilities, nanopb and PromisesObjC (fewer differing functions than
# the 7.2.0 zip's copies); AppsFlyerLib 6.2.4 default (not -Strict).
THIRD_PARTY_STATIC = [
    "AppsFlyerLib", "Protobuf", "GoogleDataTransport", "GoogleAppMeasurement",
    "FirebaseCore", "FirebaseAnalytics", "GoogleUtilities", "FirebaseMessaging",
    "nanopb", "FirebaseInstanceID", "FirebaseCoreDiagnostics", "GoogleMobileAds",
    "PromisesObjC", "FirebaseInstallations", "UserMessagingPlatform",
    "GoogleAppMeasurementIdentitySupport",
]

# Subsystems for the worklist: (name, where its code would live, patterns
# matched against the demangled symbol). The first match wins; symbols that
# match nothing are classified by the object referencing them (OBJ_RULES),
# else "other".
SUBSYSTEMS = [
    ("network",
     "Engine/porting/iOS: HttpObject/HttpObjectC/HttpObjectS + ConnectionDataDelegate/"
     "SessionDataDelegate (new files), CiOSPlatform network operations",
     [r"\bcurl_", r"CurlObject", r"HttpObject", r"NetworkOperation", r"Network(Header|Post|Form|Connection|HttpCode)",
      r"initNetwork|shutdownNetwork", r"NSURL(Session|Connection)"]),
    ("fonts",
     "Engine/porting/iOS: CiOSFont / CiOSIFFont (new), FontRendering.cpp glue",
     [r"\bFT_", r"FontObject", r"FontSystem", r"CiOSFont", r"CiOSIFFont", r"IFontIF",
      r"IPlatformRequest::(renderText|getTextInfo|registerFont|getFont|setNativeFont|deleteFontResource)",
      r"getFontSystem"]),
    ("crypto",
     "Engine/porting/iOS: CiOSPlatform crypto calls (CommonCrypto / Security)",
     [r"^_?CC(Crypt|Hmac|KeyDerivation|_MD5|_SHA)", r"\bSec(Key|Item|Random|Certificate|Policy|Trust)",
      r"publicKey(Verify|Encrypt)", r"(en|de)cryptAES128CBC", r"randomBytes"]),
    ("audio",
     "Engine/porting/iOS: KLBOpenSLNewEngine iOS glue, AudioController (RemoteIO), MP3IOSCodec",
     [r"OpenSL", r"g_audioImplementation", r"getNewAudioImplementation", r"AudioController",
      r"MP3IOSCodec", r"CAXException", r"AudioComponent|AudioUnit|AudioOutputUnit|ExtAudioFile|AudioFile",
      r"AVAudioSession", r"CiOSAudio"]),
    ("movie",
     "Engine/porting/iOS: MovieManager (AVPlayer), CiOSMovieView/CiOSMovieWidget, IMovieInterface",
     [r"Movie", r"AVPlayer", r"CVOpenGLESTexture", r"CVPixelBuffer"]),
    ("ads+SDK",
     "Engine/porting/iOS: IAdManageriOS, FirebaseExtension, KLBPlaygroundExtension, SDKWrapper, "
     "Backtrace glue (+ the third-party frameworks)",
     [r"IAdManager", r"\bGAD", r"\bFIR", r"AppsFlyer", r"Backtrace", r"KLBPlaygroundExtension",
      r"FirebaseExtension", r"SDKWrapper", r"SKWPriceInfo", r"\bUMP", r"KLBPlatformExtension"]),
    ("path+files",
     "Engine/porting/iOS: CiOSPathConv.cpp/.mm, FileDelete.cpp, CiOS*FileStream, CiOSTmpFile",
     [r"CKLBPathConv", r"KLBCreateDirectories", r"ReadFileStream", r"WriteFileStream", r"TmpFile",
      r"removeFileOrFolder", r"getFullNativePath", r"removeTmpFileNative"]),
    ("app shell",
     "Engine/porting/iOS: AppDelegate, ViewController, EAGLView, CiOSPlatform, CiOSWidget family, "
     "IMotionManageriOS / LocationManagerImplement / INotificationManageriOS (new)",
     [r"IMotionManager", r"ILocationManager", r"INotificationManager", r"CiOSPlatform", r"CiOSWidget",
      r"CiOS(Text|Web)(View|Widget)", r"CiOSActivityIndicator", r"CiOSSysResource", r"AppDelegate",
      r"EAGLView", r"ViewController", r"^_main$", r"_OBJC_CLASS_\$_", r"assertFunction"]),
]

OBJ_RULES = [
    ("network", r"Engine/source/HTTP/"),
    ("fonts", r"FontRendering|/Font"),
    ("audio", r"Engine/source/Sound/|CiOSAudio"),
    ("movie", r"Movie"),
    ("path+files", r"CiOS(PathConv|Directory|ReadFileStream|WriteFileStream|TmpFile)"),
    ("app shell", r"Engine/porting/iOS/"),
]

# Functions that are compiled on iOS but are dead in the shipped link and
# absent from the shipped executable. An undefined symbol that only they
# reference, and that -dead_strip does not keep, is not work: it leaves the
# worklist and is listed separately with the reason.
#   CurlObjectInternal (Engine/source/HTTP/CurlObjectInternal.cpp): the
#   Android curl backend of the IPlatformRequest network calls. The unit is
#   in the shipped app (NetworkManager, its __FILE__ path and "Remaining
#   connection !?"), but the shipped executable has no curl import or
#   string, no CurlObject/CurlObjectInternal typeinfo or vtable, and links
#   no libcurl. Its only callers are CAndroidRequest's network calls
#   (Android); CiOSPlatform's network calls use HttpObjectC/HttpObjectS.
DEAD_IN_SHIPPED = [
    (r"CurlObjectInternal", "CurlObjectInternal: curl backend, dead with -dead_strip, not in the shipped app"),
]

UNDEF_HEAD = re.compile(r'^Undefined symbols for architecture (\S+):$')
UNDEF_SYM = re.compile(r'^  "(?P<sym>.+)", referenced from:$')
UNDEF_REF = re.compile(r'^      (?P<fn>.+) in (?P<obj>\S+)$')
DUP_HEAD = re.compile(r"^(?:ld: )?duplicate symbol '?(?P<sym>[^' ]+)'? in:$")
DUP_OBJ = re.compile(r'^    (?P<obj>\S+)$')


def ld_command(cxx, driver_args):
    """The ld64 command line clang's driver would run, without -demangle."""
    r = subprocess.run([cxx, "-###", *driver_args], capture_output=True, text=True)
    for line in r.stderr.splitlines():
        line = line.strip()
        if line.startswith('"') and shlex.split(line)[0].endswith("/ld"):
            return [a for a in shlex.split(line) if a != "-demangle"]
    raise RuntimeError("clang -### printed no ld command:\n" + r.stderr)


def parse_ld_output(text):
    undefined = defaultdict(list)   # mangled symbol -> [(function, object)]
    duplicates = defaultdict(list)  # symbol -> [objects]
    other = []
    mode, cur = None, None
    for line in text.splitlines():
        if UNDEF_HEAD.match(line):
            mode = "undef"; continue
        m = DUP_HEAD.match(line)
        if m:
            mode, cur = "dup", m.group("sym"); duplicates[cur]; continue
        if mode == "undef":
            m = UNDEF_SYM.match(line)
            if m:
                cur = m.group("sym"); undefined[cur]; continue
            m = UNDEF_REF.match(line)
            if m and cur is not None:
                undefined[cur].append((m.group("fn"), m.group("obj"))); continue
        if mode == "dup":
            m = DUP_OBJ.match(line)
            if m:
                duplicates[cur].append(m.group("obj")); continue
        mode = None
        if line.strip():
            other.append(line)
    return undefined, duplicates, other


def demangle_all(names, cxxfilt):
    """C++ names demangled; C names shown without the Mach-O underscore."""
    if not names:
        return {}
    r = subprocess.run([cxxfilt], input="\n".join(names) + "\n", capture_output=True, text=True)
    out = r.stdout.splitlines()
    if len(out) != len(names):
        out = names
    return {n: (d[1:] if d == n and n.startswith("_") and not n.startswith("__Z") else d)
            for n, d in zip(names, out)}


def classify(demangled, objects):
    for name, _, pats in SUBSYSTEMS:
        if any(re.search(p, demangled) for p in pats):
            return name
    for name, pat in OBJ_RULES:
        if any(re.search(pat, o) for o in objects):
            return name
    return "other"


def object_names(objects, libs, out):
    """ld64 names an object by its file name only ("x.cpp.o") and an archive
    member as "libx.a(y.o)": map those back to tree paths."""
    names = defaultdict(list)
    for o in objects:
        p = Path(o)
        rel = p.relative_to(out / "objects").as_posix() if (out / "objects") in p.parents else str(p)
        names[p.name].append(rel[:-2] if rel.endswith(".o") else rel)
    return {k: " | ".join(v) for k, v in names.items()}


def link_once(cmd, log_path, header=""):
    r = subprocess.run(cmd, capture_output=True, text=True)
    log_path.write_text(header + shlex.join(cmd) + "\n\n" + r.stdout + r.stderr)
    return r.returncode, parse_ld_output(r.stderr)


def run(cxx, cxxfilt, sdk, arch, min_ios, objects, libs, out, frameworks_dir=None,
        sdk_dir=None, failed_units=(), log=print):
    link = out / "link"
    link.mkdir(parents=True, exist_ok=True)
    filelist = link / "objects.LinkFileList"
    filelist.write_text("".join(f"{o}\n" for o in objects))
    names = object_names(objects, libs, out)

    dylib_args, left_out = [], []
    for kind, name, weak in SHIPPED_DYLIBS:
        if kind == "lib":
            dylib_args.append(f"-l{name}")
        elif kind == "framework":
            dylib_args += ["-weak_framework" if weak else "-framework", name]
        elif frameworks_dir:
            dylib_args += ["-F", str(frameworks_dir), "-framework", name]
        else:
            left_out.append(name)

    # The static SDK frameworks follow the engine's own static libraries
    # (shipped __text: app objects, FreeType, Chipmunk, then the SDKs).
    static_args, static_missing = [], []
    if sdk_dir:
        static_args = ["-F", str(sdk_dir)]
        for name in THIRD_PARTY_STATIC:
            if (Path(sdk_dir) / f"{name}.framework" / name).exists():
                static_args += ["-framework", name]
            else:
                static_missing.append(name)
    else:
        static_missing = list(THIRD_PARTY_STATIC)
    left_out += static_missing

    def args(dead_strip):
        flags = [f for f in LINK_FLAGS if dead_strip or f != "-dead_strip"]
        return ["-arch", arch, "-isysroot", sdk, f"-miphoneos-version-min={min_ios}",
                "-stdlib=libc++", *flags, "-filelist", str(filelist),
                *[str(l) for l in libs], *static_args, *dylib_args]

    # 1. The build link, with the shipped flags. With -dead_strip ld64 only
    #    reports undefined symbols that live code references, and while the
    #    app shell (AppDelegate & co.) does not compile, little is live.
    exe = link / "LoveLive"
    rc, (undefined_ds, dups, other) = link_once(
        ld_command(cxx, args(True) + ["-o", str(exe), "-Xlinker", "-map",
                                      "-Xlinker", str(link / "LoveLive.map")]),
        link / "link.log")
    # The shipped executable was then stripped as Xcode does for an app
    # (STRIP_STYLE=all, a plain `strip`): its symbol table holds only
    # __mh_execute_header and the imports (1065 symbols), and its export
    # trie holds only __mh_execute_header while keeping the size the
    # unstripped trie had, which is what `strip` leaves. The stripped copy
    # is what a whole-file comparison should look at.
    stripped = None
    if rc == 0:
        stripped = link / "LoveLive.stripped"
        subprocess.run([str(Path(cxx).parent / "strip"), "-o", str(stripped), str(exe)],
                       check=True, capture_output=True)
    # 2. The worklist link: the same without -dead_strip, so that every
    #    reference from every object is resolved and reported.
    wrc, (undefined, wdups, wother) = link_once(
        ld_command(cxx, args(False) + ["-o", str(link / "LoveLive.no-dead-strip")]),
        link / "link-no-dead-strip.log")

    dem = demangle_all(sorted(set(undefined) | set(undefined_ds) | set(dups) | set(wdups)), cxxfilt)
    obj = lambda o: names.get(o, o)
    items = []
    for sym, refs in undefined.items():
        objs = sorted({obj(o) for _, o in refs})
        d = dem.get(sym, sym)
        items.append({
            "symbol": sym, "demangled": d, "subsystem": classify(d, objs),
            "live_with_dead_strip": sym in undefined_ds,
            "objects": objs,
            "references": [{"function": dem.get(f, f), "object": obj(o)} for f, o in refs],
        })
    items.sort(key=lambda i: (i["subsystem"], i["demangled"]))
    dead = []
    for pat, why in DEAD_IN_SHIPPED:
        hit = [i for i in items if not i["live_with_dead_strip"]
               and all(re.search(pat, r["function"]) for r in i["references"])]
        dead += [dict(i, reason=why) for i in hit]
        items = [i for i in items if i not in hit]
    dupl = lambda dd: [{"symbol": s, "demangled": dem.get(s, s), "objects": [obj(o) for o in os_]}
                       for s, os_ in sorted(dd.items())]
    result = {
        "ok": rc == 0,
        "returncode": rc, "returncode_no_dead_strip": wrc,
        "output": str(exe) if rc == 0 else None,
        "stripped": str(stripped) if stripped else None,
        "objects": len(objects), "libraries": [str(l) for l in libs],
        "third_party_left_out": left_out,
        "failed_units": list(failed_units),
        "undefined": items,
        "dead_in_shipped": dead,
        "undefined_with_dead_strip": sorted(dem.get(s, s) for s in undefined_ds),
        "duplicates": dupl(dups), "duplicates_no_dead_strip": dupl(wdups),
        "other_messages": other, "other_messages_no_dead_strip": wother,
    }

    # 3. The diagnostic link: undefined symbols tolerated, to see what else
    #    fails and how big the result is. Not a build. No -dead_strip, for
    #    the reason given at 1.
    diag = out / "diagnostic"
    diag.mkdir(parents=True, exist_ok=True)
    dexe = diag / "LoveLive.diagnostic-not-a-build"
    drc, (_, ddups, dother) = link_once(
        ld_command(cxx, args(False) + ["-Xlinker", "-undefined", "-Xlinker", "dynamic_lookup",
                                       "-o", str(dexe), "-Xlinker", "-map",
                                       "-Xlinker", str(diag / "LoveLive.diagnostic.map")]),
        diag / "diagnostic-link.log", header="DIAGNOSTIC, NOT A BUILD\n")
    (diag / "README").write_text(
        "DIAGNOSTIC, NOT A BUILD. Linked with -undefined dynamic_lookup and\n"
        "without -dead_strip only to learn what fails once undefined symbols\n"
        "are tolerated and to compare sizes and imports with the shipped\n"
        "executable. Do not run or ship it.\n")
    result["diagnostic"] = {
        "label": "diagnostic, not a build",
        "returncode": drc,
        "output": str(dexe) if drc == 0 else None,
        "duplicates": sorted(ddups), "messages": dother,
    }

    (link / "link-undefined.json").write_text(json.dumps(result, indent=1) + "\n")
    (link / "link-undefined.md").write_text(render_md(result))
    by = defaultdict(int)
    for i in items:
        by[i["subsystem"]] += 1
    log(f"link: {'ok' if result['ok'] else 'FAILED'} ({len(undefined_ds)} undefined with -dead_strip); "
        f"without -dead_strip {len(items)} undefined symbols ("
        + ", ".join(f"{k} {v}" for k, v in sorted(by.items(), key=lambda kv: -kv[1]))
        + f"), {len(dead)} referenced only from code dead in the shipped link, {len(wdups)} duplicate symbols")
    log(f"diagnostic link (not a build): returncode {drc}")
    return result


def render_md(res):
    sub_where = {n: w for n, w, _ in SUBSYSTEMS}
    lines = ["# iOS link worklist", "",
             f"Build link: {'OK' if res['ok'] else 'FAILED'} (ld64 return code {res['returncode']}), "
             f"{res['objects']} objects, libraries: {', '.join(Path(l).name for l in res['libraries'])}.",
             f"Third-party frameworks left out of this link: {', '.join(res['third_party_left_out']) or 'none'}.",
             "",
             "The build link uses the shipped flags, -dead_strip included; ld64 then reports only "
             f"what live code references ({len(res['undefined_with_dead_strip'])} symbols, marked "
             "**live** below). The list below comes from the same link without -dead_strip "
             f"(return code {res['returncode_no_dead_strip']}), which reports every reference.",
             "", "## Units that do not compile", "",
             "Their own references are not in the link yet; each is work in its subsystem.", ""]
    for u in res["failed_units"]:
        lines.append(f"- `{u['unit']}`: {u['first_error']}")
    lines += ["", "## Undefined symbols by subsystem", "",
             "| subsystem | symbols | where the code would live |", "|---|---|---|"]
    live = set(res["undefined_with_dead_strip"])
    groups = defaultdict(list)
    for i in res["undefined"]:
        groups[i["subsystem"]].append(i)
    order = [n for n, _, _ in SUBSYSTEMS] + ["other"]
    for n in order:
        if groups.get(n):
            lines.append(f"| {n} | {len(groups[n])} | {sub_where.get(n, '-')} |")
    lines.append(f"| total | {len(res['undefined'])} | |")
    for n in order:
        if not groups.get(n):
            continue
        lines += ["", f"### {n} ({len(groups[n])})", ""]
        byobj = defaultdict(set)
        for i in groups[n]:
            for o in i["objects"]:
                byobj[o].add(i["demangled"])
        for o in sorted(byobj):
            lines.append(f"- `{o}`")
            for s in sorted(byobj[o]):
                lines.append(f"  - `{s}`" + (" **live**" if s in live else ""))
    if res["dead_in_shipped"]:
        lines += ["", f"## Not work: referenced only from code dead in the shipped link ({len(res['dead_in_shipped'])})", ""]
        for i in res["dead_in_shipped"]:
            lines.append(f"- `{i['demangled']}`: {i['reason']}")
    if res["duplicates"] or res["duplicates_no_dead_strip"]:
        lines += ["", "## Duplicate symbols", ""]
        for d in res["duplicates"] + res["duplicates_no_dead_strip"]:
            lines.append(f"- `{d['demangled']}` in {', '.join('`%s`' % o for o in d['objects'])}")
    if res["other_messages"] or res["other_messages_no_dead_strip"]:
        lines += ["", "## Other linker messages", "", "```"] + res["other_messages"] + \
                 ["(without -dead_strip:)"] + res["other_messages_no_dead_strip"] + ["```"]
    dg = res["diagnostic"]
    lines += ["", "## Diagnostic link (diagnostic, not a build)", "",
              f"`-undefined dynamic_lookup`, return code {dg['returncode']}; "
              f"duplicates: {len(dg['duplicates'])}.", ""]
    if dg["messages"]:
        lines += ["```"] + dg["messages"][:200] + ["```"]
    return "\n".join(lines) + "\n"
