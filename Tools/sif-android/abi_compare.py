#!/usr/bin/env python3
"""Compare our per-ABI objects with a shipped (stripped) libGame.so, function by function.

  abi_compare.py --abi ABI run           pair, classify, write the reports
  abi_compare.py --abi ABI unit PATH     how the functions of one unit compare
  abi_compare.py --abi ABI show NAME     side-by-side listing of one pair (ours left)
  abi_compare.py --abi ABI find TEXT     search the findings by name / address

ABI: x86, arm64-v8a, armeabi-v7a (and x86_64, as a check of this tool).
Objects come from abi_build.py ($SIF_ABI_OUT, else <out>/abi/<abi>); the
report goes to <out>/compare-<abi>/ (findings.jsonl, summary.md, pairs.tsv).
Stdlib only; the disassembler, readelf and c++filt are the NDK's binutils.

Shipped function boundaries come from .eh_frame FDEs (x86, x86_64, arm64)
or .ARM.exidx (armeabi-v7a). Ours are the symbols of our objects, ordered
as the linker lays them out: units in Tools/sif-android/link-order.txt
order (abi_build.py's units.json), sections in object order, first copy of
a COMDAT function only, .text.startup sections first. Pairing:
  export    same name as a defined dynamic symbol of the shipped library
  unique    our function's masked bytes equal exactly one shipped function
            of the same size, kept only when in order with the other anchors
  order     between two anchors, the same number of unpaired functions on
            both sides: paired in order
  size-run  between two anchors, a run of >= 3 functions with equal sizes
            in the same order (or a shorter run whose bytes are identical)
  split     armeabi-v7a only: the linker merges identical consecutive
            .ARM.exidx entries, so one shipped range can hold several
            functions; after a function that matches the start of a range,
            the next one of ours is tried at its end (paired only if its
            bytes match there)
  call      our paired function calls F at an offset where the shipped twin
            calls G (same-size pairs only)
Classification compares the bytes of each pair with what the linker decides
masked out, using OUR relocations: call/branch targets, PC-relative / GOT /
GOTOFF displacements, adrp/add/ldr lo12 fields, movw/movt immediates,
literal-pool words; link-time relaxations (GOT load -> lea/add, bl -> blx,
erratum-843419 adrp -> adr) count as equal. Nothing is masked where our
object has no relocation.
"""

import argparse
import bisect
import collections
import concurrent.futures
import difflib
import json
import os
import pickle
import re
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import build  # noqa: E402  (DEFAULT_NDK, DEFAULT_OUT)

TARGET = Path.home() / "work/sif-target"
ABIS = {
    "x86": dict(prefix="x86-4.9/prebuilt/linux-x86_64/bin/i686-linux-android-",
                shipped=TARGET / "abis/lib/x86/libGame.so", bounds="eh_frame"),
    "x86_64": dict(prefix="x86_64-4.9/prebuilt/linux-x86_64/bin/x86_64-linux-android-",
                   shipped=TARGET / "x86_64/libGame.so", bounds="eh_frame"),
    "arm64-v8a": dict(prefix="aarch64-linux-android-4.9/prebuilt/linux-x86_64/bin/aarch64-linux-android-",
                      shipped=TARGET / "abis/lib/arm64-v8a/libGame.so", bounds="eh_frame"),
    "armeabi-v7a": dict(prefix="arm-linux-androideabi-4.9/prebuilt/linux-x86_64/bin/arm-linux-androideabi-",
                        shipped=TARGET / "abis/lib/armeabi-v7a/libGame.so", bounds="exidx"),
}
# PLT layout: (header bytes, bytes per entry); entry i belongs to .rel(a).plt entry i.
PLT = {"x86": (16, 16), "x86_64": (16, 16), "arm64-v8a": (32, 16), "armeabi-v7a": (20, 12)}
CLASSES = ["identical", "refs-differ", "same-length", "length"]
CLASS_HELP = {
    "identical": "same bytes after masking link-time fields; no checked call goes elsewhere",
    "refs-differ": "same masked bytes, but at least one call goes to a different function",
    "same-length": "same instruction count, some instructions differ",
    "length": "different instruction count",
    "unpaired": "no twin found in the shipped library (not guessed)",
}
STRONG = ("export", "unique", "call", "split")


def tool(abi, ndk, name):
    return str(ndk / "toolchains" / (ABIS[abi]["prefix"] + name))


# ---------------------------------------------------------------------------
# ELF

SHF_EXECINSTR = 0x4
SHT_SYMTAB, SHT_RELA, SHT_REL, SHT_DYNSYM, SHT_GROUP = 2, 4, 9, 11, 17


class Elf:
    def __init__(self, path):
        self.path = str(path)
        d = self.data = Path(path).read_bytes()
        self.is64 = d[4] == 2
        if self.is64:
            shoff, = struct.unpack_from("<Q", d, 0x28)
            shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x3A)
        else:
            shoff, = struct.unpack_from("<I", d, 0x20)
            shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
        self.secs = []
        for i in range(shnum):
            o = shoff + i * shentsize
            if self.is64:
                nm, ty, fl, ad, of, sz, lk, inf, al, es = struct.unpack_from("<IIQQQQIIQQ", d, o)
            else:
                nm, ty, fl, ad, of, sz, lk, inf, al, es = struct.unpack_from("<IIIIIIIIII", d, o)
            self.secs.append(dict(i=i, nm=nm, type=ty, flags=fl, addr=ad, off=of, size=sz,
                                  link=lk, info=inf, entsize=es))
        strtab = self.secs[shstrndx]
        for s in self.secs:
            s["name"] = self.cstr(strtab["off"] + s["nm"])

    def cstr(self, off):
        return self.data[off:self.data.index(b"\0", off)].decode("latin-1")

    def sec(self, name):
        for s in self.secs:
            if s["name"] == name:
                return s
        return None

    def content(self, s):
        return self.data[s["off"]:s["off"] + s["size"]]

    def symbols(self, s):
        d, st = self.data, self.secs[s["link"]]
        out = []
        n = s["size"] // (24 if self.is64 else 16)
        for k in range(n):
            o = s["off"] + k * (24 if self.is64 else 16)
            if self.is64:
                nm, info, other, shndx, val, size = struct.unpack_from("<IBBHQQ", d, o)
            else:
                nm, val, size, info, other, shndx = struct.unpack_from("<IIIBBH", d, o)
            out.append(dict(name=self.cstr(st["off"] + nm), value=val, size=size,
                            type=info & 0xF, bind=info >> 4, vis=other & 3, shndx=shndx))
        return out

    def relocs(self, s):
        d, out = self.data, []
        rela = s["type"] == SHT_RELA
        ent = (24 if rela else 16) if self.is64 else (12 if rela else 8)
        for k in range(s["size"] // ent):
            o = s["off"] + k * ent
            if self.is64:
                off, info = struct.unpack_from("<QQ", d, o)
                add = struct.unpack_from("<q", d, o + 16)[0] if rela else 0
                ty, sym = info & 0xFFFFFFFF, info >> 32
            else:
                off, info = struct.unpack_from("<II", d, o)
                add = struct.unpack_from("<i", d, o + 8)[0] if rela else 0
                ty, sym = info & 0xFF, info >> 8
            out.append((off, ty, sym, add))
        return out


# ---------------------------------------------------------------------------
# Relocation masks: which bits of our bytes the linker decides.
#
# A zone is (offset, length, ignore mask (int over the zone's bytes, little
# endian), relocation type, check) where check(ours_int, shipped_int) may
# accept a link-time relaxation and returns "eq", "relaxed" or "ne".

def _plain(ign):
    def check(o, s):
        return "eq" if (o ^ s) & ~ign == 0 else "ne"
    return check


def zone_for(abi, rtype, off, code):
    """Zone for one relocation of ours at off in code (None = no zone)."""
    if abi in ("x86", "x86_64"):
        if rtype == 0:
            return None
        n = 8 if (abi == "x86_64" and rtype in (1, 24, 26)) else 4   # R_X86_64_64/PC64/GOTOFF64
        got = (3, 43) if abi == "x86" else (9, 41, 42)
        if rtype in got and off >= 2:
            # mov foo@GOT(%reg) -> lea foo@GOTOFF(%reg): 8b -> 8d (gold relaxation)
            def check(o, s):
                if (o ^ s) & 0xFFFF == 0:
                    return "eq"
                if o & 0xFF == 0x8B and s & 0xFF == 0x8D and (o ^ s) & 0xFF00 == 0:
                    return "relaxed"
                if o & 0xFFFF == 0x15FF and s & 0xFFFF == 0xE867:     # call *GOT -> addr32 call
                    return "relaxed"
                return "ne"
            return (off - 2, 2 + n, ((1 << (8 * n)) - 1) << 16, rtype, check)
        return (off, n, (1 << (8 * n)) - 1, rtype, _plain((1 << (8 * n)) - 1))
    if abi == "armeabi-v7a":
        if rtype in (0, 40):                      # NONE, V4BX
            return None
        if rtype in (1, 27, 28, 29):              # PC24, PLT32, CALL, JUMP24
            def check(o, s):
                if (o ^ s) & 0xFF000000 == 0:
                    return "eq"
                if o >> 24 == 0xEB and s >> 25 == 0x7D:       # bl -> blx (Thumb target)
                    return "relaxed"
                return "ne"
            return (off, 4, 0x00FFFFFF, rtype, check)
        if rtype in (43, 44, 45, 46, 47, 48, 49):  # MOVW/MOVT abs, prel, brel
            return (off, 4, 0x000F0FFF, rtype, _plain(0x000F0FFF))
        return (off, 4, 0xFFFFFFFF, rtype, _plain(0xFFFFFFFF))
    # arm64
    if rtype == 0:
        return None
    if rtype in (257, 260):                      # ABS64, PREL64
        return (off, 8, (1 << 64) - 1, rtype, _plain((1 << 64) - 1))
    w = int.from_bytes(code[off:off + 4], "little")
    if (w & 0x1F000000) == 0x10000000:           # adr / adrp
        ign = 0x60FFFFE0
        def check(o, s):
            if (o ^ s) & ~ign == 0:
                return "eq"
            if (o ^ s) & ~ign == 0x80000000:      # adrp -> adr (erratum 843419 fix)
                return "relaxed"
            return "ne"
        return (off, 4, ign, rtype, check)
    if (w & 0x7C000000) == 0x14000000:           # b / bl
        return (off, 4, 0x03FFFFFF, rtype, _plain(0x03FFFFFF))
    if (w & 0xFE000000) == 0x54000000 or (w & 0x7E000000) == 0x34000000:   # b.cond, cbz/cbnz
        return (off, 4, 0x00FFFFE0, rtype, _plain(0x00FFFFE0))
    if (w & 0x7E000000) == 0x36000000:           # tbz/tbnz
        return (off, 4, 0x0007FFE0, rtype, _plain(0x0007FFE0))
    if (w & 0x1F800000) == 0x12800000:           # movz/movk/movn
        return (off, 4, 0x001FFFE0, rtype, _plain(0x001FFFE0))
    if (w & 0x1F000000) == 0x11000000 or (w & 0x3B000000) == 0x39000000:   # add imm, ldr/str uimm
        ign = 0x003FFC00
        def check(o, s):
            if (o ^ s) & ~ign == 0:
                return "eq"
            # GOT load relaxed to an add of the address: ldr xD,[xN,#lo] -> add xD,xN,#lo
            if rtype == 312 and (s & 0xFFC00000) == 0x91000000 and (o ^ s) & 0x3FF == 0:
                return "relaxed"
            if (s & 0xFC000000) == 0x14000000:     # erratum 843419 veneer branch
                return "relaxed"
            return "ne"
        return (off, 4, ign, rtype, check)
    return (off, 4, 0xFFFFFFFF, rtype, _plain(0xFFFFFFFF))


CALL_TYPES = {"x86": (2, 4), "x86_64": (2, 4), "armeabi-v7a": (1, 27, 28, 29),
              "arm64-v8a": (282, 283)}


def is_call(abi, code, zone):
    """Is the zone the target of a call/jump instruction (not a data reference)?"""
    off, rtype = zone[0], zone[3]
    if rtype not in CALL_TYPES[abi]:
        return False
    if abi in ("x86", "x86_64"):
        return (off >= 1 and code[off - 1] in (0xE8, 0xE9)) or \
            (off >= 2 and code[off - 2] == 0x0F and 0x80 <= code[off - 1] <= 0x8F)
    return True


def call_target(abi, addr, zone, s_int):
    """Shipped target of a call/branch zone (is_call) of the function at addr."""
    off, n, ign, rtype, _ = zone
    if abi in ("x86", "x86_64"):
        d = s_int & 0xFFFFFFFF
        d -= (1 << 32) if d & 0x80000000 else 0
        return addr + off + 4 + d
    if abi == "armeabi-v7a":
        imm = s_int & 0xFFFFFF
        imm -= (1 << 24) if imm & 0x800000 else 0
        t = addr + off + 8 + imm * 4
        if s_int >> 25 == 0x7D:
            t += ((s_int >> 24) & 1) * 2
        return t & ~1
    imm = s_int & 0x3FFFFFF
    imm -= (1 << 26) if imm & 0x2000000 else 0
    return addr + off + imm * 4


# ---------------------------------------------------------------------------
# Our objects

class Func:
    __slots__ = ("fid", "name", "unit", "obj", "sec", "secname", "value", "size", "code",
                 "zones", "relsyms", "global_", "startup", "A", "M", "data", "alias")


class Ours:
    def __init__(self, abi, objdir, units):
        self.abi, self.objdir = abi, objdir
        self.funcs, self.order, self.by_global = {}, [], {}
        self.local = {}          # (unit, name) -> fid
        self.aliases = {}        # name -> other names at the same address (C1/C2, D1/D2)
        self.units = []
        startup, rest = [], []
        for u in units:
            path = objdir / u["object"]
            if not path.exists():
                continue
            self.units.append(u["unit"])
            for f in self.load(u["unit"], path):
                if f.fid in self.funcs:          # later COMDAT copy: the linker drops it
                    continue
                self.funcs[f.fid] = f
                for nm in (f.name,) + f.alias:
                    if f.global_:
                        self.by_global.setdefault(nm, f.fid)
                    else:
                        self.local.setdefault((f.unit, nm), f.fid)
                if f.alias:
                    self.aliases[f.name] = f.alias
                (startup if f.startup else rest).append(f.fid)
        self.order = startup + rest

    def load(self, unit, path):
        e = Elf(path)
        symtab = next((s for s in e.secs if s["type"] == SHT_SYMTAB), None)
        if symtab is None:
            return []
        syms = e.symbols(symtab)
        rels = collections.defaultdict(list)
        for s in e.secs:
            if s["type"] in (SHT_REL, SHT_RELA):
                rels[s["info"]] += e.relocs(s)
        mapsyms = collections.defaultdict(list)    # ARM $a/$d mapping symbols
        for sy in syms:
            if sy["name"][:2] in ("$a", "$d", "$t", "$x"):
                mapsyms[sy["shndx"]].append((sy["value"], sy["name"][1]))
        bysec = collections.defaultdict(list)
        for sy in syms:
            if 0 < sy["shndx"] < len(e.secs) and sy["type"] in (0, 2) and sy["name"] \
                    and not sy["name"].startswith(("$", ".L")):
                bysec[sy["shndx"]].append(sy)
        out = []
        for s in e.secs:
            if not (s["flags"] & SHF_EXECINSTR) or s["size"] == 0 or s["type"] != 1:
                continue
            cand = sorted(bysec.get(s["i"], []), key=lambda x: (x["value"], x["type"] != 2))
            fns = [sy for sy in cand if sy["type"] == 2]
            if not fns:                        # assembler sources: label to label
                fns = [sy for sy in cand if sy["bind"] != 0] or cand
                seen = set()
                fns = [sy for sy in fns if not (sy["value"] in seen or seen.add(sy["value"]))]
                for k, sy in enumerate(fns):
                    end = fns[k + 1]["value"] if k + 1 < len(fns) else s["size"]
                    sy = dict(sy, size=end - sy["value"])
                    fns[k] = sy
            code = e.content(s)
            alias = collections.defaultdict(list)    # one function per address
            uniq = []
            for sy in fns:
                if uniq and uniq[-1]["value"] == sy["value"]:
                    alias[id(uniq[-1])].append(sy["name"])
                else:
                    uniq.append(sy)
            for sy in uniq:
                if sy["size"] <= 0:
                    continue
                f = Func()
                f.name, f.unit, f.obj, f.sec, f.secname = sy["name"], unit, str(path), s["i"], s["name"]
                f.global_ = sy["bind"] in (1, 2)
                f.fid = f.name if f.global_ else f"{f.name} [{unit}]"
                f.value, f.size = sy["value"], sy["size"]
                f.alias = tuple(alias[id(sy)])
                f.code = code[f.value:f.value + f.size]
                f.startup = s["name"].startswith(".text.startup")
                f.zones, f.relsyms = [], []
                for off, ty, si, add in sorted(rels.get(s["i"], [])):
                    if not f.value <= off < f.value + f.size:
                        continue
                    z = zone_for(self.abi, ty, off - f.value, f.code)
                    if z is None:
                        continue
                    sy2 = syms[si] if si < len(syms) else None
                    f.zones.append(z)
                    f.relsyms.append(self.symref(unit, e, sy2, add))
                ms = sorted(mapsyms.get(s["i"], []))
                f.data = [(a - f.value, b) for a, b in ms if f.value <= a < f.value + f.size] \
                    if ms else []
                f.A = int.from_bytes(f.code, "little")
                m = (1 << (8 * f.size)) - 1
                for off, n, ign, _, _ in f.zones:
                    m &= ~(((1 << (8 * n)) - 1) << (8 * off))
                f.M = m
                out.append(f)
        return out

    def symref(self, unit, e, sy, add):
        """What a relocation refers to: ('fn', name, global?) / ('sec', name) / None."""
        if sy is None:
            return None
        if sy["type"] == 3:                    # section symbol
            return ("sec", e.secs[sy["shndx"]]["name"] if sy["shndx"] < len(e.secs) else "")
        if sy["shndx"] == 0:
            return ("ext", sy["name"])
        return ("fn" if sy["type"] == 2 else "data", sy["name"], sy["bind"] != 0, unit)

    def resolve(self, ref):
        """fid of a relocation's target if it is one of our functions."""
        if ref is None:
            return None
        if ref[0] == "fn":
            return self.by_global.get(ref[1]) if ref[2] else self.local.get((ref[3], ref[1]))
        if ref[0] == "ext":
            return self.by_global.get(ref[1])
        return None


# ---------------------------------------------------------------------------
# The shipped library

class Shipped:
    def __init__(self, abi, path, ndk):
        self.abi, self.path = abi, str(path)
        e = self.elf = Elf(path)
        t = e.sec(".text")
        self.tlo, self.thi = t["addr"], t["addr"] + t["size"]
        self.tdata = e.content(t)
        self.exports, self.dynname = {}, {}
        dyn = e.sec(".dynsym")
        dsyms = e.symbols(dyn)
        for sy in dsyms:
            if sy["type"] == 2 and sy["shndx"] != 0:
                a = sy["value"] & ~1
                self.exports.setdefault(sy["name"], a)
                self.dynname.setdefault(a, set()).add(sy["name"])
        self.plt = {}
        plt = e.sec(".plt")
        rp = e.sec(".rela.plt") or e.sec(".rel.plt")
        if plt and rp:
            hdr, ent = PLT[abi]
            for k, (off, ty, si, add) in enumerate(e.relocs(rp)):
                self.plt[plt["addr"] + hdr + k * ent] = dsyms[si]["name"]
        if ABIS[abi]["bounds"] == "exidx":
            x = e.sec(".ARM.exidx")
            starts = set()
            for k in range(x["size"] // 8):
                w, = struct.unpack_from("<I", e.data, x["off"] + 8 * k)
                v = w & 0x7FFFFFFF
                v -= 0x80000000 if v & 0x40000000 else 0
                a = (x["addr"] + 8 * k + v) & ~1
                if self.tlo <= a < self.thi:
                    starts.add(a)
            self.starts = sorted(starts)
            ends = self.starts[1:] + [self.thi]
            self.size = {a: b - a for a, b in zip(self.starts, ends)}
        else:
            r = subprocess.run([tool(abi, ndk, "readelf"), "--debug-dump=frames", self.path],
                               capture_output=True, text=True)
            size = {}
            for m in re.finditer(r" FDE cie=\w+ pc=([0-9a-f]+)\.\.([0-9a-f]+)", r.stdout):
                a, b = int(m.group(1), 16), int(m.group(2), 16)
                if self.tlo <= a < self.thi and b > a:
                    size[a] = max(size.get(a, 0), b - a)
            self.starts = sorted(size)
            self.size = size

    def code(self, a, n):
        return self.tdata[a - self.tlo:a - self.tlo + n]

    def names_at(self, a):
        """Names a shipped address is known by (PLT import or dynamic symbols)."""
        if a in self.plt:
            return {self.plt[a].split("@")[0]}
        return {n.split("@")[0] for n in self.dynname.get(a, ())}


# ---------------------------------------------------------------------------
# Instruction counts (x86: from the disassembler; ARM: words)

INSN_RE = re.compile(r"^\s*([0-9a-f]+):\t([0-9a-f ]+)\t(.*)$")


def x86_starts(abi, ndk, path, args):
    """Instruction start offsets per section (objects) or addresses (library)."""
    r = subprocess.run([tool(abi, ndk, "objdump"), "-d", "--no-show-raw-insn"] + args + [path],
                       capture_output=True, text=True)
    out = collections.defaultdict(list)
    sec = None
    for l in r.stdout.splitlines():
        if l.startswith("Disassembly of section "):
            sec = l[len("Disassembly of section "):].rstrip(":")
            continue
        m = re.match(r"^\s*([0-9a-f]+):\t(\S.*)$", l)
        if m and not re.match(r"^[0-9a-f]{2}( [0-9a-f]{2})*\s*$", m.group(2)):
            out[sec].append(int(m.group(1), 16))
    return out


# ---------------------------------------------------------------------------
# Pairing and classification

class Comparer:
    def __init__(self, abi, S, O, ndk, log):
        self.abi, self.S, self.O, self.ndk, self.log = abi, S, O, ndk, log
        self.o2s, self.s2o, self.how = {}, {}, {}
        self.gi = {a: i for i, a in enumerate(S.starts)}
        self.sint = {}

    def pair(self, fid, a, how):
        if fid in self.o2s or a in self.s2o:
            return False
        self.o2s[fid], self.s2o[a], self.how[fid] = a, fid, how
        return True

    def s_int(self, a, n):
        k = (a, n)
        if k not in self.sint:
            self.sint[k] = int.from_bytes(self.S.code(a, n), "little")
        return self.sint[k]

    def bytes_equal(self, f, a, prefix=False):
        """Masked bytes equal (size must match, or with prefix=True: f is the
        start of the shipped range). Returns (equal, relaxed count)."""
        sz = self.S.size.get(a)
        if sz is None or (sz != f.size and not (prefix and sz > f.size)):
            return False, 0
        r = self.masked_eq(f, self.s_int(a, f.size))
        return (False, 0) if r is None else (True, r)

    def masked_eq(self, f, B):
        """None if f's bytes differ from B outside the linker's fields, else
        the number of fields equal only through a relaxation."""
        if (f.A ^ B) & f.M:
            return None
        relaxed = 0
        for (off, n, ign, rt, check) in f.zones:
            sh = 8 * off
            mk = (1 << (8 * n)) - 1
            r = check((f.A >> sh) & mk, (B >> sh) & mk)
            if r == "ne":
                return None
            relaxed += r == "relaxed"
        return relaxed

    # -- pairing --------------------------------------------------------------
    def run_pairing(self):
        O, S = self.O, self.S
        for name, a in S.exports.items():
            if name in O.by_global and a in self.gi and self.S.size[a] > 0:
                self.pair(O.by_global[name], a, "export")
        self.log(f"  export pairs: {len(self.o2s)}")
        bysize = collections.defaultdict(list)
        for a in S.starts:
            bysize[S.size[a]].append(a)
        # .ARM.exidx: the linker merges identical consecutive entries, so a
        # shipped range can hold several functions; match our function
        # against the start of a range too (indexed by its first 16 bytes).
        arm = self.abi == "armeabi-v7a"
        byhead = collections.defaultdict(list)
        if arm:
            for a in S.starts:
                if S.size[a] >= 16:
                    byhead[S.code(a, 16)].append(a)
        hits, rev = {}, collections.defaultdict(list)
        for fid in O.order:
            if fid in self.o2s:
                continue
            f = O.funcs[fid]
            h = [a for a in bysize.get(f.size, ()) if a not in self.s2o and self.bytes_equal(f, a)[0]]
            if arm and not h and f.size >= 16 and not any(z[0] < 16 for z in f.zones):
                h = [a for a in byhead.get(f.code[:16], ())
                     if a not in self.s2o and self.bytes_equal(f, a, prefix=True)[0]]
            if len(h) == 1:
                hits[fid] = h[0]
                rev[h[0]].append(fid)
        uniq = {fid: a for fid, a in hits.items() if len(rev[a]) == 1}
        # anchors: exports and unique matches that are in the same order on both sides
        oi = {fid: i for i, fid in enumerate(O.order)}
        cands = sorted([(oi[f], self.gi[a], f, a) for f, a in self.o2s.items() if f in oi]
                       + [(oi[f], self.gi[a], f, a) for f, a in uniq.items()])
        keep = lis(cands)
        for i, j, f, a in keep:
            self.pair(f, a, "unique")
        self.log(f"  unique matches: {len(uniq)}, in order: {len(keep)}")
        if arm:
            self.split_ranges(oi)
            keep = lis(sorted((oi[f], self.gi[a], f, a) for f, a in self.o2s.items()))
        anchors = [(-1, -1)] + [(i, j) for i, j, _, _ in keep] + [(len(O.order), len(S.starts))]
        for (i0, j0), (i1, j1) in zip(anchors, anchors[1:]):
            fo = [f for f in O.order[i0 + 1:i1] if f not in self.o2s]
            gs = [a for a in S.starts[j0 + 1:j1] if a not in self.s2o]
            self.fill_gap(fo, gs, i0 >= 0, i1 < len(O.order))
        self.log(f"  after order filling: {len(self.o2s)}")
        for _ in range(10):
            n = self.propagate_calls()
            if arm:
                n += self.split_ranges(oi)
            if not n:
                break
        self.log(f"  after call propagation: {len(self.o2s)}")

    def split_ranges(self, oi):
        """armeabi-v7a: the linker merges identical consecutive .ARM.exidx
        entries, so a shipped range can hold several functions. Functions
        are contiguous (4-aligned, no padding), so after a pair whose bytes
        match, our next function must start right after it ('split').
        A function matched only as the start of a longer range is kept only
        when its end is confirmed: a range start, or our next function
        matching right there. Unconfirmed prefix matches are unpaired."""
        S, O, n = self.S, self.O, 0
        for fid, a in sorted(self.o2s.items(), key=lambda x: x[1]):
            f = O.funcs[fid]
            if not self.match_at(f, a):
                continue
            chain, k, pos = [(fid, a)], oi[fid], a + f.size
            while S.tlo <= pos < S.thi and pos not in self.s2o:
                k += 1
                g = O.order[k] if k < len(O.order) else None
                if g is None or g in self.o2s or not self.match_at(O.funcs[g], pos):
                    break
                chain.append((g, pos))
                pos += O.funcs[g].size
            last, lp = chain[-1]
            end = lp + O.funcs[last].size
            if not (end in S.size or end >= S.thi):
                chain.pop()                       # its end is not confirmed
                if not chain:
                    self.unpair(fid)
                    continue
            for g, p in chain:
                self.add_start(p)
                self.add_start(p + O.funcs[g].size)
                if g != fid:
                    self.pair(g, p, "split")
                    n += 1
        self.gi = {x: i for i, x in enumerate(S.starts)}
        return n

    def match_at(self, f, pos):
        """f's masked bytes equal the shipped bytes at pos, which must be the
        start of a range or inside one with room for f."""
        S = self.S
        k = bisect.bisect_right(S.starts, pos) - 1
        if k < 0:
            return False
        r = S.starts[k]
        if pos + f.size > r + S.size[r]:
            return False
        if pos == r and S.size[r] == f.size:
            return self.bytes_equal(f, pos)[0]
        B = int.from_bytes(S.code(pos, f.size), "little")
        return self.masked_eq(f, B) is not None

    def unpair(self, fid):
        a = self.o2s.pop(fid)
        del self.s2o[a]
        del self.how[fid]

    def tlo_ok(self, pos):
        return self.S.tlo <= pos < self.S.thi

    def add_start(self, pos):
        """Make pos a range start by splitting the range that contains it."""
        S = self.S
        if pos in S.size:
            return
        r = S.starts[bisect.bisect_right(S.starts, pos) - 1]
        end = r + S.size[r]
        if not r < pos < end:
            return
        S.size[r], S.size[pos] = pos - r, end - pos
        bisect.insort(S.starts, pos)

    def fill_gap(self, fo, gs, left, right):
        if not fo or not gs:
            return
        if len(fo) == len(gs) and left and right:
            for f, a in zip(fo, gs):
                self.pair(f, a, "order")
            return
        sm = difflib.SequenceMatcher(None, [self.O.funcs[f].size for f in fo],
                                     [self.S.size[a] for a in gs], autojunk=False)
        pi, pj = 0, 0
        lb = left
        for i, j, n in sm.get_matching_blocks():
            ok = n >= 3 or (n > 0 and all(self.bytes_equal(self.O.funcs[fo[i + k]], gs[j + k])[0]
                                          for k in range(n)))
            if not ok and n > 0:
                continue
            if n == 0:               # the terminating block
                self.fill_small(fo[pi:], gs[pj:], lb, right)
                break
            self.fill_small(fo[pi:i], gs[pj:j], lb, True)
            for k in range(n):
                self.pair(fo[i + k], gs[j + k], "size-run")
            pi, pj, lb = i + n, j + n, True

    def fill_small(self, fo, gs, left, right):
        if fo and len(fo) == len(gs) and left and right:
            for f, a in zip(fo, gs):
                self.pair(f, a, "order")

    def propagate_calls(self):
        votes = collections.defaultdict(set)
        for fid, a in list(self.o2s.items()):
            f = self.O.funcs[fid]
            if self.S.size.get(a) != f.size:
                continue
            B = self.s_int(a, f.size)
            for z, ref in zip(f.zones, f.relsyms):
                t = self.O.resolve(ref)
                if t is None or t in self.o2s or not is_call(self.abi, f.code, z):
                    continue
                tgt = call_target(self.abi, a, z, (B >> (8 * z[0])) & ((1 << (8 * z[1])) - 1))
                if tgt is None or tgt not in self.gi or tgt in self.s2o:
                    continue
                votes[t].add(tgt)
        n = 0
        taken = collections.Counter(next(iter(v)) for v in votes.values() if len(v) == 1)
        for t, v in votes.items():
            if len(v) == 1:
                a = next(iter(v))
                if taken[a] == 1 and self.pair(t, a, "call"):
                    n += 1
        return n

    # -- classification -------------------------------------------------------
    def ref_checks(self, f, a):
        """(differing, unchecked) call references of a pair of equal size."""
        ne = unk = 0
        B = self.s_int(a, f.size)
        for z, ref in zip(f.zones, f.relsyms):
            if not is_call(self.abi, f.code, z):
                continue
            tgt = call_target(self.abi, a, z, (B >> (8 * z[0])) & ((1 << (8 * z[1])) - 1))
            t = self.O.resolve(ref)
            if tgt not in self.S.plt and t is not None and t in self.o2s:
                ne += self.o2s[t] != tgt
                continue
            names = self.S.names_at(tgt)
            name = ref[1] if ref and ref[0] in ("ext", "fn") else None
            if name and names:
                ne += not names & {name, *self.O.aliases.get(name, ())}
            else:
                unk += 1
        return ne, unk

    def counts(self, pairs):
        """Instruction counts of ours and shipped for the given pairs."""
        if self.abi not in ("x86", "x86_64"):
            return ({f: self.O.funcs[f].size // 4 for f, a in pairs},
                    {a: self.S.size[a] // 4 for f, a in pairs})
        objs = sorted({self.O.funcs[f].obj for f, a in pairs})
        per = {}
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            for o, st in zip(objs, ex.map(lambda o: x86_starts(self.abi, self.ndk, o, []), objs)):
                per[o] = st
        no = {}
        for f, a in pairs:
            fn = self.O.funcs[f]
            st = per[fn.obj].get(fn.secname, [])
            no[f] = sum(1 for x in st if fn.value <= x < fn.value + fn.size)
        cache = Path(self.cache_dir) / "shipped-insns.pickle"
        key = (self.S.path, os.path.getmtime(self.S.path))
        st = None
        if cache.exists():
            k, st = pickle.loads(cache.read_bytes())
            st = st if k == key else None
        if st is None:
            st = x86_starts(self.abi, self.ndk, self.S.path, ["-j", ".text"]).get(".text", [])
            cache.write_bytes(pickle.dumps((key, st)))
        ns = {}
        for f, a in pairs:
            ns[a] = bisect.bisect_left(st, a + self.S.size[a]) - bisect.bisect_left(st, a)
        return no, ns

    def classify_all(self):
        res = {}
        neq = []
        for fid, a in self.o2s.items():
            f = self.O.funcs[fid]
            eq, relaxed = self.bytes_equal(f, a)
            r = {"relaxed": relaxed}
            if eq:
                ne, unk = self.ref_checks(f, a)
                r.update(refs_ne=ne, refs_unknown=unk,
                         **{"class": "refs-differ" if ne else "identical"})
                r["n_ours"] = r["n_shipped"] = None
            else:
                neq.append((fid, a))
            res[fid] = r
        no, ns = self.counts(neq) if neq else ({}, {})
        eqn = self.counts([(f, a) for f, a in self.o2s.items() if res[f].get("class")]) \
            if self.abi not in ("x86", "x86_64") else None
        for fid, a in self.o2s.items():
            r = res[fid]
            if "class" in r:
                n = (eqn[0][fid] if eqn else None)
                r["n_ours"] = r["n_shipped"] = n
                continue
            r["n_ours"], r["n_shipped"] = no[fid], ns[a]
            r["class"] = "same-length" if no[fid] == ns[a] else "length"
            if self.S.size[a] == self.O.funcs[fid].size:
                r["refs_ne"], r["refs_unknown"] = self.ref_checks(self.O.funcs[fid], a)
        self.result = res


def lis(items):
    """Longest subsequence of items (sorted by first key) increasing in the second."""
    tails, prev, idx = [], [None] * len(items), []
    for k, it in enumerate(items):
        p = bisect.bisect_left(tails, it[1])
        if p == len(tails):
            tails.append(it[1])
            idx.append(k)
        else:
            tails[p] = it[1]
            idx[p] = k
        prev[k] = idx[p - 1] if p else None
    out, k = [], idx[-1] if idx else None
    while k is not None:
        out.append(items[k])
        k = prev[k]
    return out[::-1]


# ---------------------------------------------------------------------------
# Reports

def demangle(abi, ndk, names):
    names = list(names)
    r = subprocess.run([tool(abi, ndk, "c++filt")], input="\n".join(names),
                       capture_output=True, text=True)
    out = r.stdout.splitlines()
    return dict(zip(names, out)) if len(out) == len(names) else {n: n for n in names}


def write_reports(K, out, abi, ndk):
    O, S = K.O, K.S
    out.mkdir(parents=True, exist_ok=True)
    dm = demangle(abi, ndk, [f.name for f in O.funcs.values()])
    findings = []
    for fid in O.order:
        f = O.funcs[fid]
        rec = {"kind": "ours", "fid": fid, "name": dm.get(f.name, f.name), "symbol": f.name,
               "unit": f.unit, "size": f.size}
        a = K.o2s.get(fid)
        if a is None:
            rec.update(shipped=None, **{"class": "unpaired"})
        else:
            rec.update(shipped=f"{a:#x}", shipped_size=S.size[a], how=K.how[fid],
                       guess=K.how[fid] not in STRONG, **K.result[fid])
        findings.append(rec)
    sfind = []
    for a in S.starts:
        if a not in K.s2o:
            rec = {"kind": "shipped", "shipped": f"{a:#x}", "size": S.size[a]}
            if S.names_at(a):
                rec["dynsym"] = sorted(S.names_at(a))
            sfind.append(rec)
    with open(out / "findings.jsonl", "w") as fh:
        for rec in findings + sfind:
            fh.write(json.dumps(rec) + "\n")
    with open(out / "pairs.tsv", "w") as fh:
        fh.write("shipped\tclass\thow\tsize_ours\tsize_shipped\tunit\tname\n")
        for r in sorted((r for r in findings if r["shipped"]), key=lambda r: int(r["shipped"], 16)):
            fh.write(f"{r['shipped']}\t{r['class']}\t{r['how']}\t{r['size']}\t{r['shipped_size']}"
                     f"\t{r['unit']}\t{r['name']}\n")

    paired = [r for r in findings if r["shipped"]]
    c = collections.Counter(r["class"] for r in findings)
    L = [f"# {abi}: our objects vs the shipped libGame.so\n",
         f"Shipped: `{S.path}`  ", f"Objects: `{O.objdir}` ({len(O.units)} units)\n",
         "## Totals\n",
         f"- shipped functions ({ABIS[abi]['bounds']} boundaries in .text): {len(S.starts)}",
         f"- our functions (COMDAT copies counted once): {len(O.funcs)}",
         f"- paired: {len(paired)} ({sum(1 for r in paired if not r['guess'])} by export/unique/"
         f"call, {sum(1 for r in paired if r['guess'])} by order)",
         f"- unpaired: ours {c['unpaired']}, shipped {len(sfind)}",
         f"- pairs equal only through a link-time relaxation: "
         f"{sum(1 for r in paired if r.get('relaxed'))}\n",
         "| class | functions | by order (guess) | meaning |", "|---|---|---|---|"]
    for k in CLASSES + ["unpaired"]:
        g = sum(1 for r in findings if r["class"] == k and r.get("guess"))
        L.append(f"| {k} | {c[k]} | {g} | {CLASS_HELP[k]} |")
    L += ["", "| pairing method | pairs | identical |", "|---|---|---|"]
    for m, n in collections.Counter(r["how"] for r in paired).most_common():
        L.append(f"| {m} | {n} | {sum(1 for r in paired if r['how'] == m and r['class'] == 'identical')} |")
    L += ["", "## Per unit (link order)\n",
          "| unit | ours | paired | " + " | ".join(CLASSES) + " | unpaired |",
          "|---|---|---|" + "---|" * len(CLASSES) + "---|"]
    byunit = collections.defaultdict(list)
    for r in findings:
        byunit[r["unit"]].append(r)
    for u in O.units:
        rs = byunit.get(u, [])
        if not rs:
            continue
        cu = collections.Counter(r["class"] for r in rs)
        L.append(f"| {u} | {len(rs)} | {sum(1 for r in rs if r['shipped'])} | "
                 + " | ".join(str(cu[k]) for k in CLASSES) + f" | {cu['unpaired']} |")
    L += ["", LIMITS]
    (out / "summary.md").write_text("\n".join(L) + "\n")
    st = {"abi": abi, "shipped": S.path, "objects": str(O.objdir.parent), "o2s": K.o2s, "how": K.how,
          "sizes": {a: S.size[a] for a in K.s2o}}
    (out / "state.pickle").write_bytes(pickle.dumps(st))
    return findings


LIMITS = """## Limits

- Bytes are compared with our relocations masked: a field the linker fills
  is not compared, so a call to the wrong function can only be caught by
  the reference check (calls/tail calls only; data references unchecked).
- 'order' and 'size-run' pairs are guesses from layout; a wrong one shows as
  'length' or 'same-length'. Unpaired functions were not guessed at all.
- Inlining differences (a function of ours that shipped inlined, or the
  reverse) leave functions unpaired and can shift order pairing in a gap.
- armeabi-v7a: function sizes come from .ARM.exidx starts (next start minus
  start), so a function followed by code without unwind entries (assembler)
  looks longer.
"""


# ---------------------------------------------------------------------------
# show

def listing(abi, ndk, path, args, base):
    """[(offset from base, text, relocation target or None)] from the disassembler."""
    r = subprocess.run([tool(abi, ndk, "objdump"), "-d", "-z", "--no-show-raw-insn"] + args + [path],
                       capture_output=True, text=True)
    out = []
    for l in r.stdout.splitlines():
        m = re.match(r"^\s*([0-9a-f]+):\s+(R_\w+)\s+(\S+)", l)
        if m:
            if out:
                out[-1][2] = m.group(3)
            continue
        m = re.match(r"^\s*([0-9a-f]+):\t+(\S.*)$", l)
        if not m or re.match(r"^[0-9a-f]{2}( [0-9a-f]{2})*\s*$", m.group(2)):
            continue
        out.append([int(m.group(1), 16) - base, re.sub(r"\s+", " ", m.group(2)).strip(), None])
    return out


BRANCH_RE = re.compile(r"\b(call|callq|jmp|jmpq|j[a-z]+|b|bl|blx|b\.[a-z]+|b[a-z]{2}|bl[a-z]{2}|cbn?z|tbn?z)"
                       r"(\s+(?:[wx]\d+,\s*)?(?:#\d+,\s*)?)(?:0x)?([0-9a-f]+)$")


def normalise(abi, t, size, base):
    """Display form: comments dropped, branch targets inside the function as
    L<offset>, others as T."""
    if abi in ("x86", "x86_64"):
        t = re.sub(r"\s#.*$", "", t)
    else:
        t = re.sub(r"\s*(;|//)\s.*$", "", t)
    t = re.sub(r"\s*<[^>]*>", "", t).strip()
    m = BRANCH_RE.search(t)
    if m:
        x = int(m.group(3), 16) - base
        t = t[:m.start()] + m.group(1) + m.group(2) + (f"L{x:x}" if 0 <= x < size else "T")
    return t


def skeleton(t):
    t = re.sub(r"\[(x\d+|sp)\]", r"[\1,#0]", t)
    t = re.sub(r"^(adrp?\s+x\d+,\s*)[0-9a-fx]+", r"\1N", t)
    return re.sub(r"-?(0x[0-9a-f]+|\b\d+\b)", "N", t)


def relaxed_here(K, f, a, ours, ship, i, j):
    """Do the zones of our instruction i all match shipped instruction j
    (eq or relaxed) when laid over it?"""
    end = ours[i + 1][0] if i + 1 < len(ours) else f.size
    ok = False
    for z in f.zones:
        off, n = z[0], z[1]
        if not (off < end and ours[i][0] < off + n):
            continue
        so = ship[j][0] + off - ours[i][0]
        o = int.from_bytes(f.code[off:off + n], "little")
        s = int.from_bytes(K.S.code(a + so, n), "little")
        r = z[4](o, s)
        if r == "ne":
            return False
        ok = True
    return ok


def side_by_side(K, fid, ndk, width=58):
    """Ours left, shipped right. Instructions are aligned on their shape;
    an instruction of ours carrying a relocation is compared with its
    numbers masked (shown as N on the right too), others exactly."""
    O, S, abi = K.O, K.S, K.abi
    f = O.funcs[fid]
    a = K.o2s[fid]
    ours = [x for x in listing(abi, ndk, f.obj, ["-r", "-j", f.secname], f.value)
            if 0 <= x[0] < f.size]
    ship = listing(abi, ndk, S.path, [f"--start-address={a:#x}",
                                      f"--stop-address={a + S.size[a]:#x}"], 0)
    for x in ship:
        x[0] -= a
    if f.data:                                   # ARM literal pools: words on both sides
        starts = [d[0] for d in f.data]

        def isdata(off):
            k = bisect.bisect_right(starts, off) - 1
            return k >= 0 and f.data[k][1] == "d"
        for x in ours:
            if isdata(x[0]):
                x[1] = ".word 0x" + f.code[x[0]:x[0] + 4][::-1].hex()
        for x in ship:
            if isdata(x[0]):
                x[1] = ".word 0x" + S.code(a + x[0], 4)[::-1].hex()
    zoned = set()
    zs = [(z[0], z[0] + z[1]) for z in f.zones]
    for k, x in enumerate(ours):
        end = ours[k + 1][0] if k + 1 < len(ours) else f.size
        if any(lo < end and x[0] < hi for lo, hi in zs):
            zoned.add(k)
    no = [normalise(abi, t, 0 if k in zoned else f.size, 0) for k, (_, t, _) in enumerate(ours)]
    ns = [normalise(abi, t, S.size[a], a) for _, t, _ in ship]
    res = K.result[fid]
    L = [f"ours:    {fid}  [{f.unit}]  {f.size} bytes",
         f"shipped: {a:#x}  {S.size[a]} bytes  (paired by {K.how[fid]})",
         f"class:   {res['class']}  (relaxed {res.get('relaxed', 0)}, calls differing "
         f"{res.get('refs_ne', '-')}, unchecked {res.get('refs_unknown', '-')})",
         "", "L<x>: branch inside the function; T: elsewhere; N: a number the linker fills"
         " (ours has a relocation there); '!' marks a difference, '~' a link-time"
         " relaxation (equal)", ""]
    sm = difflib.SequenceMatcher(None, [skeleton(t) for t in no], [skeleton(t) for t in ns],
                                 autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        for k in range(max(i2 - i1, j2 - j1)):
            i, j = i1 + k, j1 + k
            l = r = ""
            mark = "!"
            if i < i2 and j < j2:
                lo, ro = no[i], ns[j]
                if i in zoned:
                    lo, ro = skeleton(lo), skeleton(ro)
                mark = " " if lo == ro else "!"
                if mark == "!" and i in zoned and relaxed_here(K, f, a, ours, ship, i, j):
                    mark = "~"
                l, r = lo, ro
            elif i < i2:
                l = no[i]
            else:
                r = ns[j]
            if i < i2:
                l = f"{ours[i][0]:5x} {l}" + (f"  <{ours[i][2]}>" if ours[i][2] else "")
            if j < j2:
                r = f"{ship[j][0]:5x} {r}"
            L.append(f"{l[:width]:<{width}} {mark} {r[:width]}")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# main

def load(abi, objects, shipped, ndk, log):
    uj = objects / "units.json"
    if not uj.exists():
        sys.exit(f"no {uj}: run abi_build.py --abi {abi} first")
    units = json.loads(uj.read_text())["units"]
    log(f"shipped: {shipped}")
    S = Shipped(abi, shipped, ndk)
    log(f"  {len(S.starts)} functions in .text")
    O = Ours(abi, objects / "objects", units)
    log(f"objects: {objects} ({len(O.units)} units, {len(O.funcs)} functions)")
    return S, O


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="\n".join(__doc__.splitlines()[2:8]))
    ap.add_argument("cmd", choices=["run", "show", "unit", "find"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--abi", required=True, choices=sorted(ABIS))
    ap.add_argument("--out", type=Path, default=build.DEFAULT_OUT,
                    help="base directory (as for abi_build.py); report in <out>/compare-<abi>")
    ap.add_argument("--objects", type=Path, default=None,
                    help="abi_build.py output (default $SIF_ABI_OUT or <out>/abi/<abi>)")
    ap.add_argument("--shipped", type=Path, default=None)
    ap.add_argument("--ndk", type=Path, default=build.DEFAULT_NDK)
    ap.add_argument("--all", action="store_true", help="unit: list identical functions too")
    a = ap.parse_args()
    ndk = a.ndk.expanduser().resolve()
    base = a.out.expanduser().resolve()
    env = os.environ.get("SIF_ABI_OUT")
    objects = (a.objects or (Path(env) if env else base / "abi" / a.abi)).expanduser().resolve()
    shipped = (a.shipped or ABIS[a.abi]["shipped"]).expanduser().resolve()
    out = base / f"compare-{a.abi}"
    log = lambda *x: print("[abi-compare]", *x, file=sys.stderr, flush=True)

    if a.cmd == "run":
        S, O = load(a.abi, objects, shipped, ndk, log)
        K = Comparer(a.abi, S, O, ndk, log)
        out.mkdir(parents=True, exist_ok=True)
        K.cache_dir = out
        K.run_pairing()
        K.classify_all()
        write_reports(K, out, a.abi, ndk)
        log(f"reports in {out}")
        print((out / "summary.md").read_text().split("## Per unit")[0])
        return

    fj = out / "findings.jsonl"
    if not fj.exists():
        sys.exit(f"no {fj}: run `abi_compare.py --abi {a.abi} run` first")
    recs = [json.loads(l) for l in open(fj)]

    if a.cmd == "unit":
        mine = [r for r in recs if r["kind"] == "ours" and (a.arg or "") in r["unit"]]
        order = CLASSES + ["unpaired"]
        for u in dict.fromkeys(r["unit"] for r in mine):
            rs = [r for r in mine if r["unit"] == u]
            c = collections.Counter(r["class"] for r in rs)
            print(f"{u}: {len(rs)} functions, " + ", ".join(f"{k} {c[k]}" for k in order if c[k]))
            for r in sorted(rs, key=lambda r: order.index(r["class"])):
                if r["class"] == "identical" and not a.all:
                    continue
                if r["shipped"]:
                    g = " GUESS" if r["guess"] else ""
                    n = f"{r['n_ours']}/{r['n_shipped']}" if r.get("n_ours") is not None else ""
                    print(f"  {r['class']:<12} {r['shipped']:>9} {r['size']:>5}/{r['shipped_size']:<5} "
                          f"{n:>9} {r['how']}{g}  {r['name']}")
                else:
                    print(f"  {'unpaired':<12} {'':>9} {r['size']:>5}  {r['name']}")
            print()
        return

    if a.cmd == "find":
        q = a.arg or ""
        for r in recs:
            if q in " ".join(str(r.get(k, "")) for k in ("name", "fid", "symbol", "shipped", "dynsym")):
                print(json.dumps(r))
        return

    if a.cmd == "show":
        q = a.arg or ""
        st = pickle.loads((out / "state.pickle").read_bytes())
        ours = [r for r in recs if r["kind"] == "ours"]
        if q.startswith("0x"):
            hits = [r for r in ours if r["shipped"] == q]
        else:
            hits = ([r for r in ours if q in (r["fid"], r["symbol"], r["name"])]
                    or [r for r in ours if q in r["name"] or q in r["fid"]])
        if len(hits) != 1:
            print(f"{len(hits)} matches" + (":" if hits else ""))
            for r in hits[:50]:
                print(f"  {r['fid']}  {r['name']}  [{r['unit']}]")
            return
        S, O = load(a.abi, Path(st["objects"]), Path(st["shipped"]), ndk, lambda *x: None)
        K = Comparer(a.abi, S, O, ndk, log)
        K.cache_dir = out
        S.size.update(st["sizes"])           # ranges as split while pairing
        for fid, ad in st["o2s"].items():
            if fid in O.funcs:
                K.pair(fid, ad, st["how"][fid])
        fid = hits[0]["fid"]
        if fid not in K.o2s:
            print(f"{fid} is not paired; our listing:")
            f = O.funcs[fid]
            for o, t, rel in listing(a.abi, ndk, f.obj, ["-r", "-j", f.secname], f.value):
                if 0 <= o < f.size:
                    print(f"  {o:5x} {t}" + (f"  <{rel}>" if rel else ""))
            return
        K.result = {fid: hits[0]}
        print(side_by_side(K, fid, ndk))


if __name__ == "__main__":
    main()
