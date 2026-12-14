# Comparing the other Android ABIs (x86, arm64-v8a, armeabi-v7a)

The APK ships libGame.so for four ABIs, all from the same commit and NDK
r11c clang 3.8. x86_64 is built exactly by `build.py` and judged by the
external checker. The other three are only witnesses; these two scripts
compare our code with them function by function, in the style of
`Tools/sif-ios/compare.py`.

| file | what |
|---|---|
| `abi_build.py` | compiles every libGame unit for one ABI (objects only, no link) |
| `abi_compare.py` | pairs our functions with the stripped shipped library and classifies them |

## Run

    python3 Tools/sif-android/abi_build.py   --abi arm64-v8a --out ~/work/agents/<you>/out -j16
    python3 Tools/sif-android/abi_compare.py --abi arm64-v8a --out ~/work/agents/<you>/out run
    python3 Tools/sif-android/abi_compare.py --abi arm64-v8a --out ~/work/agents/<you>/out unit CKLBUIList
    python3 Tools/sif-android/abi_compare.py --abi arm64-v8a --out ~/work/agents/<you>/out show updateCell
    python3 Tools/sif-android/abi_compare.py --abi arm64-v8a --out ~/work/agents/<you>/out find 0x2a41c0

- `--abi`: `x86`, `arm64-v8a`, `armeabi-v7a`; `x86_64` also works (same
  command as build.py) and is how the comparer was checked: on the
  replay-pass110 and replay-pass111 trees it reports exactly the checker's
  differing functions (4, then 3) and every other function identical.
- Objects go to `$SIF_ABI_OUT`, else `<out>/abi/<abi>/objects`, with
  `units.json` (link order, the exact command of each unit). DWARF is
  stripped from the objects (symbols and relocations kept) unless
  `--keep-debug`. A whole ABI takes under a minute with -j16; about 12 MB.
- `--only TEXT` recompiles just the units whose path contains TEXT
  (the other objects stay); `--cflags="..."` appends flags to every
  command (for flag experiments: use the `=` form).
- Reports go to `<out>/compare-<abi>/`: `summary.md` (totals, per-unit
  table), `findings.jsonl` (one record per function of ours, and one per
  unpaired shipped function), `pairs.tsv`. `--objects DIR` compares
  another `abi_build.py` output (e.g. a variant built with `SIF_ABI_OUT`).
- `unit PATH` lists the non-identical functions of the matching units
  (`--all` for every function). `show NAME|0xADDR` prints our function
  (left) against the shipped one (right): branch targets inside the
  function as `L<offset>`, others as `T`, numbers the linker fills (where
  our object has a relocation) as `N`; `!` marks a difference, `~` a
  link-time relaxation. The `!` marks of `show` are a reading aid; the class
  comes from the byte comparison below.

The shipped libraries are read from `~/work/sif-target/abis/lib/<abi>/`
(`--shipped` to override). Tools: the NDK's own binutils (objdump,
readelf, c++filt) per ABI; Python stdlib only.

## How it works

Shipped function boundaries: `.eh_frame` FDEs (x86, x86_64, arm64: exact
start and size) and `.ARM.exidx` (armeabi-v7a: starts only; the linker
merges identical consecutive entries, so one range can hold several small
functions, see `split` below).

Our functions: the symbols of our objects (one function per address: C1/C2
and D1/D2 aliases count once), in the order the linker lays them out:
units in `link-order.txt` order, sections in object order, the first copy
of a COMDAT function only, `.text.startup` sections first.

Pairing (method recorded per pair):

| method | |
|---|---|
| export | the name of a defined dynamic symbol of the shipped library |
| unique | our masked bytes equal exactly one shipped function (armeabi-v7a: or the start of one range), kept only if in order with the other anchors |
| split | armeabi-v7a: the next function of ours right after a matching one, paired only if its bytes match there; a function whose end is not confirmed (a range start, or the next function matching) is left unpaired |
| order | between two anchors, as many unpaired functions on both sides: paired in order (a guess) |
| size-run | between two anchors, >= 3 consecutive equal sizes, or a shorter run whose bytes match (a guess) |
| call | our paired function calls F where its same-size shipped twin calls G |

Classes:

| class | meaning |
|---|---|
| identical | same bytes, except fields that OUR relocations say the linker fills, and no checked call goes to a different function |
| refs-differ | same masked bytes, but a call goes elsewhere (callee paired differently, or a different import) |
| same-length | same instruction count (ARM: words), some bytes differ |
| length | different instruction count |
| unpaired | no twin found; nothing is guessed beyond `order`/`size-run` |

Masking is per relocation of ours, by field: x86/x86_64 the 4 (or 8)
bytes (call targets, `@GOTOFF`, `@GOTPC` for the `__x86.get_pc_thunk`
sequence, rip-relative and GOT displacements); arm64 adrp/adr immhi:immlo,
add/ldr/str lo12, b/bl imm26, conditional/test branches, movz/movk;
armeabi-v7a bl/b imm24, movw/movt imm16, whole literal-pool words. Link-time
relaxations accepted as equal (and counted as `relaxed`): gold's
`mov foo@GOT(%reg)` -> `lea foo@GOTOFF(%reg)` (8b -> 8d) and
`call *GOT` -> `addr32 call`; arm64 GOT `ldr` -> `add`, erratum-843419
`adrp` -> `adr` and veneer branches; ARM `bl` -> `blx` to Thumb code.
Call references are checked where the shipped target is known: a paired
function of ours, a PLT entry (import name) or a dynamic symbol. Data
references are not checked.

## Flags (abi_build.py ABIS table)

| ABI | flags | status |
|---|---|---|
| x86 | NDK defaults: `-O2 -fstack-protector-strong`, android-9 headers | proven (8525 of 8850 functions identical at replay-pass111) |
| arm64-v8a | `-O3 -fstack-protector`, android-21, `-DPNG_ARM_NEON_OPT=0` (shipped png_read_filter_row installs only the C filters) | proven (8618 of 8744 identical) |
| armeabi-v7a | NDK armeabi-v7a arm-mode defaults, the 2013 Android.mk arm branch (`-O3 -mcpu=cortex-a8 -mfloat-abi=softfp -fPIC -march=armv7-a -ffunction-sections -funwind-tables -fstack-protector -fno-short-enums`, `-mfpu=neon`, `-D_ARM_ASSEM_`, Tremolo `.s` files), android-9, then **fit flags `-mcpu=arm1136jf-s -mfpu=vfp`** | NOT pinned, see below |

armeabi-v7a: the shipped code is ARMv6 code: the ARMv6 CP15 barrier
`mcr p15, 0, rX, c7, c10, 5` (453 times, no `dmb` at all), `uxtb`
everywhere but almost no `movw`/`movt`/`ubfx`, VFP (not NEON) arithmetic.
clang 3.8 emits `dmb ish` and movw/movt for every armv7-a/cortex-a8
combination tried (armv7 or armv5te triple, integrated or GNU as).
Measured on source/UISystem (1564 functions, identical count):
2013 flags alone 407; `-mcpu=cortex-a9`/`a15` 217; `-march=armv6
-mcpu=arm1176jzf-s` (NEON fpu left) 1133; `-mcpu=arm1176jzf-s -mfpu=vfp`
or `-mcpu=mpcore -mfpu=vfp` 1438; **`-mcpu=arm1136jf-s -mfpu=vfp` 1456**
(the same with an armv5te triple or with the integrated assembler);
`-mcpu=arm1136j-s` 1416; `-mfpu=vfpv3-d16` 1395; with `-O2` 1286; with
`-fstack-protector-strong` 1216; `-mfloat-abi=soft` 504. So: ARMv6 + VFPv2,
-O3, plain -fstack-protector. Which real command line (an NDK armeabi build
with other LOCAL_CFLAGS? a different CPU?) produced it is unknown; treat
armeabi-v7a results as a weaker witness than x86/arm64 (whole library at
replay-pass111: 8184 of 8758 identical, 294 unpaired).

Other unknowns:
- `Android/CKLBDbgCommunicator.cpp` does not compile with android-9 .. 19
  headers (uses `errno`/`EAGAIN` without `<errno.h>`; android-21's
  `<sys/socket.h>` chain provides them), yet x86 shows android-9 headers
  elsewhere (gl2ext.h). abi_build.py compiles that unit with android-21 for
  x86 and armeabi-v7a (`UNIT_PLATFORM`); unproven.
- The tree has only the x86-64 `pnglibconf.h`; all ABIs are staged with it.
- arm64 was linked with ld.bfd, the others with gold; no link is done
  here, so link-level facts (order of COMDAT copies, .dynsym) are not
  checked.

## Limits

- Objects, not a linked library: fields the linker fills are masked, so a
  wrong data reference is invisible; a wrong callee shows only through
  the reference check.
- `order`/`size-run` pairs are layout guesses; a wrong one shows up as
  `length`/`same-length` (summary.md separates guessed pairs).
  Unpaired functions were never guessed.
- Functions inlined on one side only stay unpaired and can stop order
  pairing in their gap.
- armeabi-v7a: range sizes come from merged .ARM.exidx entries; a function
  matched only as the start of a longer range whose end cannot be
  confirmed is left unpaired (conservative), and asm without unwind entries
  (Tremolo `.s`) lengthens the preceding range.
- x86 instruction counts come from the disassembler; ARM counts are words
  (literal pools included).
