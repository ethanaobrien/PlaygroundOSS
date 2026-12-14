# Tools/sif-ios: building the engine for iOS and comparing it with the shipped app

Target: the arm64 slice of the shipped LoveLive 9.11 executable
(`~/work/sif-ios/ref/LoveLive.arm64`; Xcode 13.2.1 / Apple clang 13.0.0
clang-1300.0.29.30, ld64-711, SDK iPhoneOS 15.2, min iOS 10.0, stripped).

| file | runs on | what |
|---|---|---|
| `build.py` | macOS | compiles every engine unit plus the iOS port to arm64 objects |
| `remote.sh` | Linux | ships the tree to a Mac, runs `build.py` there, fetches the results |
| `compare.py` | Linux | compares our objects with the shipped executable, function by function |
| `link.py` | macOS | the link step (called by `build.py`) |
| `link_order.py` | Linux | derives `link-order.txt`, the shipped object order, from the comparer's pairs |

## Build

The exact toolchain is an expanded (not installed) Xcode 13.2.1 on the Mac
`ethanobrien@10.8.0.3`. All settings go on one command line (the
environment does not carry over between separate shell calls), and every
user of the Mac needs their own remote directory:

    SIF_IOS_FETCH_OBJECTS=1 \
    SIF_IOS_REMOTE_DIR='~/sif-ios-build/<you>' \
    SIF_IOS_OUT=$HOME/work/agents/<you>/out \
    SIF_IOS_DEVELOPER_DIR='~/sif-ios-build/xcode-13.2.1/Xcode.app/Contents/Developer' \
    sh Tools/sif-ios/remote.sh ethanobrien@10.8.0.3 [build.py options]

- `SIF_IOS_REMOTE_DIR`: directory on the Mac; `src/` in it is replaced on
  every run, the build goes to `out/`.
- `SIF_IOS_OUT`: local directory for `results.md`, `results.json`, `logs/`
  and, with `SIF_IOS_FETCH_OBJECTS=1`, `objects/` (the `.o` files, laid out
  by tree path: `objects/Engine/source/Core/CKLBTask.cpp.o`).
- `SIF_IOS_DEVELOPER_DIR`: the Xcode to use (unset: the Mac's selected one).

`build.py` options: `--cxx-std gnu++NN` (default gnu++98, see below),
`--only TEXT` (units whose path contains TEXT), `--list`, `--cflags "..."`
(extra flags for every unit, for experiments; e.g. `--cflags=-Oz`
overrides `-Os`).

Flags, and the evidence for them so far (see `build.py` for the rest):

- `-Os`: 6647 of 7170 paired functions are instruction-identical with it
  (measured with `compare.py`, Dec 2026).
- `gnu++98`: shipped `~CiOSTmpFile` has an `_Unwind_Resume` landing pad;
  C++11 and later make the destructor noexcept (`__clang_call_terminate`).
- `-fvisibility=hidden`, RTTI on, exceptions on for C++, MRC (no
  `-fobjc-arc`: shipped app methods have no `objc_retain`/`objc_release`).
- Units are compiled by absolute path with
  `-fmacro-prefix-map=<repo>=/Users/buildserver/.jenkins/workspace/p-lovelive-build-ipa-product`,
  so `__FILE__` in asserts equals the shipped strings.
- Stack protector and the machine outliner are the compiler defaults and
  match: `___stack_chk_guard` loads and `OUTLINED_FUNCTION_n` bodies are
  identical in paired functions.

## Link

`build.py` links everything that compiled with `link.py`, as the shipped
executable was linked (ld64 through `clang++ -###`, `-dead_strip -ObjC
-fobjc-link-runtime`, rpath `@executable_path/Frameworks`, the shipped 39
dylibs in the shipped order), then strips a copy as Xcode does for an app
(plain `strip`). Give the SDK directory on the Mac:

    ... sh Tools/sif-ios/remote.sh ethanobrien@10.8.0.3 --sdk-dir '~/sif-ios-build/<you>/sdks'

Output in `<out>/link/`: `LoveLive` (with symbols), `LoveLive.stripped`,
`LoveLive.map` (ld64 `-map`), `link.log`, `link-undefined.{md,json}`; a
link without `-dead_strip` and a diagnostic `-undefined dynamic_lookup`
link are run for the worklist (see `link.py`).

Object order: `link-order.txt` is the shipped object order (Xcode's
Compile Sources order), derived from the comparer's pairs by
`link_order.py` (`SIF_IOS_OUT=... python3 Tools/sif-ios/link_order.py
--write` after `compare.py run`); build.py links the objects in that order.
At its derivation the 327 placeable units were in strictly increasing
shipped address order with no interleaving (two single-function outliers).

Units of the Android list that the iOS app did not compile are in
`build.py` IOS_EXCLUDE / IOS_PORT_EXCLUDE, each with its evidence.

### Third-party SDKs (`--sdk-dir`)

The directory holds the headers the port includes and, for the link, one
`<Name>.framework` per SDK with the arm64 slice of its binary
(`lipo -thin arm64`). Nothing of it is committed. The static ones are linked
in the order their code sits in shipped `__text` (`link.py`
THIRD_PARTY_STATIC). Versions were established from the shipped binary's
strings and then by comparing each candidate's functions with the shipped
ones (`compare.py run --objects` over our objects plus the archive members):

| framework | version | from | why this copy |
|---|---|---|---|
| AppsFlyerLib | 6.2.4 | github.com/AppsFlyerSDK/AppsFlyerFramework tag 6.2.4, `iOS/` (not `iOS-Strict/`) | getSDKVersion "6.2.4"; 705 of 748 paired identical vs 580 of 717 for Strict |
| GoogleMobileAds | 8.13.0 | CocoaPods Google-Mobile-Ads-SDK 8.13.0 tarball (sha256 0ed49f9d…) | "afma-sdk-i-v8.13.0" |
| UserMessagingPlatform | 2.0.0 | CocoaPods GoogleUserMessagingPlatform 2.0.0 tarball (b0e306bd…) | cfstring "2.0.0" |
| FirebaseAnalytics, GoogleAppMeasurement, GoogleAppMeasurementIdentitySupport | 8.9.1 | Firebase 8.9.1 zip (github firebase-ios-sdk release v8.9.1, Firebase.zip sha256 e03dc8fe…), FirebaseAnalytics/ | "fire-analytics" 8.9.1, kFIRLibraryVersionID 80901000; PodsDummy_GoogleAppMeasurementIdentitySupport (not in 7.2.0's zip) |
| GoogleUtilities, nanopb, PromisesObjC | as in the 8.9.1 zip | same zip | fewer differing functions than the 7.2.0 zip's copies: GoogleUtilities 289 identical / 0 length-differing vs 270 / 9, nanopb 54 vs 50 identical, PromisesObjC 253 vs 251 |
| FirebaseCore, FirebaseCoreDiagnostics, FirebaseInstallations, FirebaseInstanceID, FirebaseMessaging, GoogleDataTransport (8.0.1), Protobuf | as in the 7.2.0 zip | Firebase 7.2.0 zip (release CocoaPods-7.2.0, Firebase.zip sha256 558490a4…), FirebaseAnalytics/, FirebaseMessaging/, FirebasePerformance/Protobuf | FIRFirebaseVersion "7.2.0", GDT user agent 8.0.1; the 8.9.1 copies differ far more (Messaging 328 identical / 60 length vs 322 / 0; GoogleDataTransport 246 / 16 vs 301 / 0) |
| Backtrace, Backtrace_PLCrashReporter (dynamic) | backtrace-cocoa 1.7.2, PLCrashReporter 1.5.4 | the shipped IPA's Payload/LoveLive.app/Frameworks binaries (arm64 slice), linked against only | built with Xcode 13.3.1, not reproducible here |

The prebuilt zips reproduce the shipped SDK code: the remaining
`same-length` pairs in those frameworks are the comparer's view of a GOT
load of an external data symbol in the archive member that ld64 turned
into a direct load in the linked file. Building the 7.2.0 source pods with
Xcode 13.2.1 was therefore not needed.

## Compare

    export SIF_IOS_OUT=$HOME/work/agents/<you>/out    # where objects/ is
    python3 Tools/sif-ios/compare.py run               # ~10 s; writes $SIF_IOS_OUT/compare/
    python3 Tools/sif-ios/compare.py unit CiOSPlatform.mm      # one unit (substring of its path)
    python3 Tools/sif-ios/compare.py unit Core/CKLBTask.cpp --all
    python3 Tools/sif-ios/compare.py show CKLBTask::getFromScriptHandle   # side by side
    python3 Tools/sif-ios/compare.py show 0x10002e738  # by shipped address
    python3 Tools/sif-ios/compare.py find 0x10001e724  # findings record(s)

`unit` on a unit with no object of ours (one that does not compile yet,
e.g. `CiOSPlatform.mm`) lists the unpaired shipped functions whose estimated
origin names it (vtable slots of its class, its Objective-C methods).

Options: `--objects DIR`, `--shipped EXE`, `--out DIR`. Needs Python 3 and
`llvm-objdump`, `llvm-cxxfilt` (LLVM 14+) on PATH (or `LLVM_OBJDUMP`,
`LLVM_CXXFILT`). `show` and `unit` read the state left by the last `run`.

Output in `<out>/compare/`:

- `summary.md`: counts, pair classes, pairing methods, shipped functions by
  estimated origin, a per-unit table, limits.
- `findings.jsonl`: one record per function of ours (`kind: ours`: unit,
  shipped address, `how` it was paired, `guess`, `class`, instruction
  counts, `callers_agree/disagree`, `suspect`; unpaired ones say whether
  they are `expected` in shipped) and per unpaired shipped function
  (`kind: shipped`: `origin`, `origin_how`, ObjC method name, the name our
  code calls it by if it is a callee we lack).
- `pairs.tsv`: pairs in shipped address order.
- `strings.md`: C strings of our objects absent from shipped `__cstring`.
- `vtables.md`: vtable slot counts, ours vs shipped, per class.

### How it works

Shipped side: function boundaries from `LC_FUNCTION_STARTS`; names for
imports from the stub/GOT indirect symbols and bind opcodes; Objective-C
class/selector/IMP from `__objc_classlist`/`__objc_catlist`; C++ classes
from typeinfo objects (bound to `__cxxabiv1::*_class_type_info`) and the
vtables that point at them; C strings, CFStrings, selector/class/ivar refs.

Our side: per-object symbols and relocations; weak (inline/template)
copies are taken once, from the first unit in build order.

Pairing, in this order (each pair records its method):

| method | evidence | guess? |
|---|---|---|
| objc | same class (+/-) and selector | no |
| vtable | slot n of our vtable for class C = slot n of shipped vtable for C (located through the typeinfo word, so virtual-base offsets are handled) | no |
| string | a C string / CFString referenced by exactly one function on each side | no |
| call | a paired caller pair calls, at aligned positions, two unpaired functions | no |
| order | between two paired functions of one unit, ours has n unpaired functions and shipped has n unpaired functions between their twins | yes |
| shape | normalised instruction sequence occurs exactly once on each side | yes |

Votes are accepted only when the leading candidate has more than twice the
votes of the runner-up in both directions. Non-anchor candidates whose
bodies differ in length are rejected when more already-paired callers
contradict them (their twin does not reference the candidate) than confirm.

Normalisation removes only what the linker decides: branch/call targets
and adrp pages become what they refer to (paired function, import name,
string contents, selector, class, ivar, vtable+offset, data), adrp and nop
are dropped (ld64's linker-optimisation hints turn adrp+add into adr+nop,
adrp+ldr into nop+ldr-literal, GOT loads of local symbols into adr), GOT
loads become address materialisations, and intra-function branch targets
become offsets from the function start. Data references are equal when the
bytes are equal (constants, jump tables, literals), or when the data symbol
was paired by position from otherwise matching pairs.

Details that keep linker decisions from showing as differences:

- Our objects' foldable linker-optimisation hints (LC_LINKER_OPTIMIZATION_HINT
  AdrpAddLdr/Str, AdrpLdrGotLdr/Str to a symbol defined in the image) are
  applied as ld64 applies them: the address materialisation is folded into
  the load/store (`ldr xD, [<sym+off>]`) when the address is a multiple of
  the access size, or for a load (not ldrb/ldrh) 4-byte aligned; otherwise
  the `adr` + access through it stays, as in the linked code.
- Shipped adrp pages are tracked over the function's control flow (merged
  at joins; jump-table targets start from the dispatching `br`), so a page
  register reused in another block still resolves.
- A reference of ours to the function itself is a position in it (`L+0x0`).
- Data symbols are paired from the references of paired functions (the
  instructions both sides have in common, also in functions that differ),
  and the functions a paired table points to (property tables of
  member-function pointers, yajl callback tables, luaL_Reg lists) are
  paired with the shipped table's entries at the same offsets (`data`).
- A call to a function we do not build (prebuilt FreeType/Chipmunk,
  compiler-rt, a function not written yet) matches the shipped function
  when every aligned call site of a paired function names it the same;
  `shape` never pairs a shipped function so named.

Classes of a pair: `identical`; `refs-unknown` (same instructions, some
references not checkable); `refs-differ` (same instructions, a reference
goes elsewhere); `same-length` (same instruction count, some instruction
differs: registers, immediates, order); `length`.

Estimated origin of an unpaired shipped function: ObjC class prefix
(GAD/GAM/UMP = GoogleMobileAds, FIR/APM/GDT/GUL/FBL = Firebase, GPB =
Protobuf, AF/AppsFlyer, the app's own classes = iOS port), RTTI class of the
vtable it sits in, a source-path string it uses (Jenkins path = engine,
`/Pods/X/` = X, Chipmunk2D's author path), the name our code calls it by
(`FT_*` FreeType, `cp*` Chipmunk), else the common origin of both address
neighbours (ld64 keeps each object's functions together).

### Limits

- Our functions that shipped dead-stripped (no caller in shipped) cannot
  pair; "unreferenced" unpaired functions are mostly that.
- Inlining differences change which functions exist. A function inlined in
  one build but not the other leaves an unpaired function, and can make a
  string or call anchor pair a caller with a helper. Treat `length` pairs
  with a large size ratio and records with `suspect: true` with care.
- Identical bodies (C1/C2 constructors, tiny accessors) can be swapped;
  `shape` never pairs non-unique bodies, but `call`/`order` can pick the
  twin with the same body.
- `order` and `shape` are guesses (flagged); `vtable` pairs from classes
  whose slot counts differ are not made.
- Third-party C code without strings, classes or neighbours of known origin
  stays `unknown`; the counts of third-party functions are estimates.
