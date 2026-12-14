#!/usr/bin/env python3
"""Compare our iOS arm64 objects with the shipped LoveLive executable, function by function.

  compare.py run   [--shipped EXE] [--objects DIR] [--out DIR]
  compare.py show  NAME|0xADDR     side-by-side listing of one pair
  compare.py unit  PATH            how the functions of one unit compare
  compare.py find  TEXT            search pairs by name / address

Runs on Linux; needs llvm-objdump and llvm-cxxfilt (LLVM 14 or later).

The shipped executable (Apple clang 13 / ld64-711, stripped) is described
with what survives stripping: LC_FUNCTION_STARTS boundaries, stub and GOT
import names, Objective-C metadata, C++ RTTI names with their vtables and
the C strings. Our objects (Tools/sif-ios/build.py, fetched with
SIF_IOS_FETCH_OBJECTS=1 remote.sh) have full symbols and relocations.

Functions are paired from anchors (Objective-C class+selector, vtable slots
found through RTTI names, strings referenced by one function on each side),
then by propagation through the call graph, then by guesses (link order
inside a unit, unique instruction shapes), each pair recording its method.
Each pair is compared after normalisation that removes only what the
linker decides: call/branch targets, adrp page references and the ld64
linker-optimisation-hint rewrites (adrp+add -> adr+nop, adrp+ldr ->
nop+ldr literal, GOT loads of local symbols -> adr) are replaced by what
they refer to. See README.md next to this file.
"""

import argparse
import bisect
import collections
import concurrent.futures
import difflib
import hashlib
import json
import os
import pickle
import re
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SHIPPED = Path.home() / "work/sif-ios/ref/LoveLive.arm64"
OBJDUMP = os.environ.get("LLVM_OBJDUMP", "llvm-objdump")
CXXFILT = os.environ.get("LLVM_CXXFILT", "llvm-cxxfilt")
STATE_VERSION = 4
sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------
# Mach-O reading

LC_SEGMENT_64 = 0x19
LC_SYMTAB = 0x2
LC_DYSYMTAB = 0xB
LC_DYLD_INFO = 0x22
LC_DYLD_INFO_ONLY = 0x80000022
LC_FUNCTION_STARTS = 0x26
LC_LINKER_OPTIMIZATION_HINT = 0x2E

# ld64 linker-optimisation-hint kinds whose rewrite folds an address
# materialisation into the load/store that uses it (adrp+add+ldr ->
# nop+nop+ldr literal or adrp+nop+ldr [page, #off]; the GOT forms first
# become adrp+add when the target is defined in the image).
LOH_ADRP_ADD_LDR, LOH_ADRP_LDR_GOT_LDR, LOH_ADRP_ADD_STR, LOH_ADRP_LDR_GOT_STR = 3, 4, 5, 6
LOH_FOLD = (LOH_ADRP_ADD_LDR, LOH_ADRP_LDR_GOT_LDR, LOH_ADRP_ADD_STR, LOH_ADRP_LDR_GOT_STR)

S_ZEROFILL = 0x1
S_CSTRING_LITERALS = 0x2
S_4BYTE_LITERALS = 0x3
S_8BYTE_LITERALS = 0x4
S_NON_LAZY_SYMBOL_POINTERS = 0x6
S_LAZY_SYMBOL_POINTERS = 0x7
S_SYMBOL_STUBS = 0x8
S_16BYTE_LITERALS = 0xE
S_GB_ZEROFILL = 0xC
S_THREAD_LOCAL_ZEROFILL = 0x12
ZEROFILL_TYPES = {S_ZEROFILL, S_GB_ZEROFILL, S_THREAD_LOCAL_ZEROFILL}
S_ATTR_PURE_INSTRUCTIONS = 0x80000000
S_ATTR_SOME_INSTRUCTIONS = 0x400

N_STAB = 0xE0
N_TYPE = 0x0E
N_EXT = 0x01
N_SECT = 0xE
N_UNDF = 0x0
N_WEAK_DEF = 0x80

# arm64 relocation types
R_UNSIGNED, R_SUBTRACTOR, R_BRANCH26, R_PAGE21, R_PAGEOFF12 = 0, 1, 2, 3, 4
R_GOT_PAGE21, R_GOT_PAGEOFF12, R_POINTER_TO_GOT = 5, 6, 7
R_TLVP_PAGE21, R_TLVP_PAGEOFF12, R_ADDEND = 8, 9, 10


def uleb(data, p):
    r = s = 0
    while True:
        b = data[p]
        p += 1
        r |= (b & 0x7F) << s
        s += 7
        if b < 0x80:
            return r, p


def sleb(data, p):
    r = s = 0
    while True:
        b = data[p]
        p += 1
        r |= (b & 0x7F) << s
        s += 7
        if b < 0x80:
            if b & 0x40:
                r -= 1 << s
            return r, p


class Section:
    __slots__ = ("seg", "name", "addr", "size", "offset", "flags", "reloff",
                 "nreloc", "r1", "r2", "index", "align")

    @property
    def type(self):
        return self.flags & 0xFF

    @property
    def end(self):
        return self.addr + self.size

    @property
    def full(self):
        return f"{self.seg},{self.name}"

    @property
    def is_code(self):
        return bool(self.flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS))


class Symbol:
    __slots__ = ("name", "type", "sect", "desc", "value")

    @property
    def defined(self):
        return (self.type & N_TYPE) == N_SECT and not (self.type & N_STAB)

    @property
    def external(self):
        return bool(self.type & N_EXT)

    @property
    def weak(self):
        return bool(self.desc & N_WEAK_DEF)


class MachO:
    def __init__(self, path):
        self.path = str(path)
        d = self.data = Path(path).read_bytes()
        magic, cpu, _, self.filetype, ncmds, _, _, _ = struct.unpack_from("<IiiIIIII", d, 0)
        if magic != 0xFEEDFACF:
            raise ValueError(f"{path}: not a 64-bit little-endian Mach-O")
        self.segments, self.sections, self.symbols = [], [], []
        self.indirect = []
        self.dyld_info = None
        self.function_starts = None
        self.loh = []
        off = 32
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<II", d, off)
            if cmd == LC_SEGMENT_64:
                segname = d[off + 8:off + 24].rstrip(b"\0").decode()
                vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", d, off + 24)
                nsects = struct.unpack_from("<I", d, off + 64)[0]
                self.segments.append((segname, vmaddr, vmsize, fileoff, filesize))
                p = off + 72
                for _ in range(nsects):
                    s = Section()
                    s.name = d[p:p + 16].rstrip(b"\0").decode()
                    s.seg = d[p + 16:p + 32].rstrip(b"\0").decode()
                    (s.addr, s.size, s.offset, s.align, s.reloff, s.nreloc, s.flags,
                     s.r1, s.r2, _) = struct.unpack_from("<QQIIIIIIII", d, p + 32)
                    s.index = len(self.sections) + 1
                    self.sections.append(s)
                    p += 80
            elif cmd == LC_SYMTAB:
                symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", d, off + 8)
                strtab = d[stroff:stroff + strsize]
                for i in range(nsyms):
                    strx, ty, sect, desc, value = struct.unpack_from("<IBBHQ", d, symoff + 16 * i)
                    s = Symbol()
                    e = strtab.find(b"\0", strx)
                    s.name = strtab[strx:e].decode("utf-8", "replace")
                    s.type, s.sect, s.desc, s.value = ty, sect, desc, value
                    self.symbols.append(s)
            elif cmd == LC_DYSYMTAB:
                vals = struct.unpack_from("<18I", d, off + 8)
                ioff, n = vals[12], vals[13]
                self.indirect = list(struct.unpack_from(f"<{n}I", d, ioff)) if n else []
            elif cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
                self.dyld_info = struct.unpack_from("<10I", d, off + 8)
            elif cmd == LC_FUNCTION_STARTS:
                self.function_starts = struct.unpack_from("<II", d, off + 8)
            elif cmd == LC_LINKER_OPTIMIZATION_HINT:
                dataoff, datasize = struct.unpack_from("<II", d, off + 8)
                p, e = dataoff, dataoff + datasize
                while p < e:
                    kind, p = uleb(d, p)
                    if kind == 0:
                        break
                    n, p = uleb(d, p)
                    args = []
                    for _ in range(n):
                        v, p = uleb(d, p)
                        args.append(v)
                    self.loh.append((kind, tuple(args)))
            off += size
        self._sect_by_name = {s.full: s for s in self.sections}

    def section(self, seg, name):
        return self._sect_by_name.get(f"{seg},{name}")

    def section_at(self, addr):
        for s in self.sections:
            if s.addr <= addr < s.end:
                return s
        return None

    def read(self, addr, n):
        s = self.section_at(addr)
        if s is None:
            return None
        if s.type in ZEROFILL_TYPES:
            return bytes(n)
        o = s.offset + (addr - s.addr)
        return self.data[o:o + n]

    def u64(self, addr):
        b = self.read(addr, 8)
        return struct.unpack("<Q", b)[0] if b and len(b) == 8 else None

    def u32(self, addr):
        b = self.read(addr, 4)
        return struct.unpack("<I", b)[0] if b and len(b) == 4 else None

    def cstr(self, addr, limit=4096):
        s = self.section_at(addr)
        if s is None or s.type in ZEROFILL_TYPES:
            return None
        o = s.offset + (addr - s.addr)
        end = min(s.offset + s.size, o + limit)
        e = self.data.find(b"\0", o, end)
        if e < 0:
            e = end
        return self.data[o:e].decode("utf-8", "replace")

    def relocations(self, sect):
        """[(offset, symbolnum, pcrel, length, extern, type)] of a section."""
        out = []
        for i in range(sect.nreloc):
            addr, info = struct.unpack_from("<iI", self.data, sect.reloff + 8 * i)
            out.append((addr, info & 0xFFFFFF, (info >> 24) & 1, (info >> 25) & 3,
                        (info >> 27) & 1, info >> 28))
        return out

    # -- final images only --
    def binds(self):
        """{address: (symbol name, addend)} from the bind, weak and lazy bind opcodes."""
        out = {}
        if not self.dyld_info:
            return out
        _, _, boff, bsize, woff, wsize, loff, lsize, _, _ = self.dyld_info
        for off, size, lazy in ((boff, bsize, False), (woff, wsize, False), (loff, lsize, True)):
            self._run_binds(self.data[off:off + size], lazy, out)
        return out

    def _run_binds(self, ops, lazy, out):
        p, sym, addend, seg, segoff, ptr = 0, None, 0, 0, 0, 8
        while p < len(ops):
            b = ops[p]
            p += 1
            op, imm = b & 0xF0, b & 0x0F
            if op == 0x00:
                if not lazy:
                    break
            elif op in (0x10, 0x30):
                pass
            elif op == 0x20:
                _, p = uleb(ops, p)
            elif op == 0x40:
                e = ops.index(b"\0", p)
                sym = ops[p:e].decode()
                p = e + 1
            elif op == 0x50:
                pass
            elif op == 0x60:
                addend, p = sleb(ops, p)
            elif op == 0x70:
                seg = imm
                segoff, p = uleb(ops, p)
            elif op == 0x80:
                v, p = uleb(ops, p)
                segoff = (segoff + v) & 0xFFFFFFFFFFFFFFFF
            elif op == 0x90:
                out[self.segments[seg][1] + segoff] = (sym, addend)
                segoff += ptr
            elif op == 0xA0:
                out[self.segments[seg][1] + segoff] = (sym, addend)
                v, p = uleb(ops, p)
                segoff = (segoff + ptr + v) & 0xFFFFFFFFFFFFFFFF
            elif op == 0xB0:
                out[self.segments[seg][1] + segoff] = (sym, addend)
                segoff += ptr + imm * ptr
            elif op == 0xC0:
                cnt, p = uleb(ops, p)
                skip, p = uleb(ops, p)
                for _ in range(cnt):
                    out[self.segments[seg][1] + segoff] = (sym, addend)
                    segoff += ptr + skip
            else:
                raise ValueError(f"bind opcode {b:#x}")

    def func_starts(self):
        off, size = self.function_starts
        ops = self.data[off:off + size]
        text_seg = next(s for s in self.segments if s[0] == "__TEXT")
        addr, p, out = text_seg[1], 0, []
        while p < len(ops):
            v, p = uleb(ops, p)
            if v == 0:
                break
            addr += v
            out.append(addr)
        return out

    def indirect_names(self):
        """{address of stub / pointer slot: imported symbol name}."""
        out = {}
        for s in self.sections:
            if s.type == S_SYMBOL_STUBS:
                step = s.r2
            elif s.type in (S_NON_LAZY_SYMBOL_POINTERS, S_LAZY_SYMBOL_POINTERS):
                step = 8
            else:
                continue
            for i in range(s.size // step):
                idx = self.indirect[s.r1 + i]
                if idx & 0xC0000000:
                    continue
                out[s.addr + i * step] = self.symbols[idx].name
        return out


# ---------------------------------------------------------------------------
# Disassembly

INSN_RE = re.compile(r"^\s*([0-9a-f]+):\s+(\S+)\s*(.*?)\s*$")
SECT_RE = re.compile(r"^Disassembly of section (\S+):")
HEX_RE = re.compile(r"0x[0-9a-f]+")
BRANCHES = {"b", "bl", "cbz", "cbnz", "tbz", "tbnz"}


def is_branch(m):
    return m in BRANCHES or m.startswith("b.")


def disassemble(path, extra=()):
    """{section name: [(addr, mnemonic, operands)]} for the code sections."""
    r = subprocess.run([OBJDUMP, "-d", "--no-show-raw-insn", "--print-imm-hex",
                        *extra, str(path)], capture_output=True, text=True, check=True)
    out, cur = {}, None
    for line in r.stdout.splitlines():
        m = INSN_RE.match(line)
        if m and cur is not None:
            ops = m.group(3)
            k = ops.find(" <")
            if k >= 0:
                ops = ops[:k]
            for c in ("//", ";"):
                k = ops.find(c)
                if k >= 0:
                    ops = ops[:k]
            cur.append((int(m.group(1), 16), m.group(2), ops.strip()))
            continue
        m = SECT_RE.match(line)
        if m:
            cur = out.setdefault(m.group(1), [])
    return out


def branch_target(ops):
    m = HEX_RE.findall(ops)
    return int(m[-1], 16) if m else None


MEM_RE = re.compile(r"\[(x\d+|sp)(?:, #(-?0x[0-9a-f]+|-?\d+))?\](!?)")
REG_RE = re.compile(r"^([xw])(\d+)$")


def regname(r):
    m = REG_RE.match(r)
    return f"x{m.group(2)}" if m else r


# ---------------------------------------------------------------------------
# References. A reference is a tuple whose first element is its kind:
#   ("fn", fid)          one of our functions          (ours)
#   ("sfn", addr)        a shipped function start       (shipped)
#   ("imp", name)        an imported / undefined symbol
#   ("str", text) ("cfstr", text) ("sel", name) ("cls", name) ("ivar", name)
#   ("vt", class, off) ("ti", class) ("tn", class)   vtable / typeinfo / typeinfo name
#   ("data", did, off)   our data symbol + offset       (ours)
#   ("sdata", addr)      shipped data address           (shipped)
#   ("lit", hexbytes)    our literal-section constant   (ours)
#   ("code", fid, off)   inside one of our functions    (ours)
#   ("scode", addr)      inside a shipped function      (shipped)


def fmt_ref(r, namer=None):
    k = r[0]
    if k == "fn":
        return namer(r[1]) if namer else r[1]
    if k == "sfn":
        return namer(r[1]) if namer else f"sub_{r[1]:x}"
    if k in ("str", "cfstr"):
        t = r[1]
        if len(t) > 50:
            t = t[:47] + "..."
        return ("@" if k == "cfstr" else "") + json.dumps(t)
    if k == "sdata":
        return f"data_{r[1]:x}"
    if k == "data":
        return f"{r[1]}+{r[2]:#x}" if r[2] else r[1]
    if k == "scode":
        return f"code_{r[1]:x}"
    if k == "code":
        return f"{r[1]}+{r[2]:#x}"
    if k == "vt":
        return f"vtable({r[1]})+{r[2]:#x}"
    return f"{k}({r[1]})"


# ---------------------------------------------------------------------------
# Normalisation. Each function becomes a list of (text, ref) with the
# instruction count kept separately. adrp is dropped (its page is folded
# into the instruction that completes the address), nop is dropped (ld64
# leaves one per rewritten adrp pair), and GOT loads become address
# materialisations, so both the unoptimised and the LOH-rewritten forms
# reduce to "adr xD, <ref>" or "<load> xD, [<ref>]".

def access_size(m, reg):
    """Bytes accessed by a load/store mnemonic with first register reg."""
    if m.endswith("b") or m.startswith(("ldrsb", "ldurb", "ldursb")):
        return 1
    if m.endswith("h") or m.startswith(("ldrsh", "ldursh")):
        return 2
    if m.startswith("ldrsw"):
        return 4
    return {"w": 4, "x": 8, "s": 4, "d": 8, "q": 16, "b": 1, "h": 2}.get(reg[:1], 8)


CALL_CLOBBERED = tuple(f"x{i}" for i in range(19)) + ("x30",)
NO_DEST = ("st", "cmp", "cmn", "tst", "ccmp", "fcmp", "prfm")


def page_states(insns, start, end, noreturn=None):
    """For a linked function: the adrp pages that reach each instruction,
    [{reg: page}] by instruction index, merged over the function's control
    flow (a page register reused in another block, after a later write to
    that register in address order, still resolves)."""
    n = len(insns)
    index = {a: i for i, (a, _, _) in enumerate(insns)}
    succ = [[] for _ in range(n)]
    for i, (a, m, ops) in enumerate(insns):
        nxt = [i + 1] if i + 1 < n else []
        if m in ("ret", "br", "brk") or m.startswith("ret"):
            continue
        if is_branch(m) and m != "bl":
            t = branch_target(ops)
            tgt = [index[t]] if t is not None and t in index else []
            succ[i] = tgt if m == "b" else tgt + nxt
        elif m == "bl" and noreturn is not None and noreturn(branch_target(ops)):
            continue                    # the next block is not reached from here
        else:
            succ[i] = nxt

    def transfer(i, st):
        a, m, ops = insns[i]
        if m == "adrp":
            st = dict(st)
            st[regname(ops.split(",")[0])] = branch_target(ops)
            return st
        if m in ("bl", "blr"):
            return {r: v for r, v in st.items() if r not in CALL_CLOBBERED}
        if not ops or (is_branch(m) and m != "bl"):
            return st
        parts = [x.strip() for x in ops.split(",")]
        if m == "mov" and len(parts) == 2 and regname(parts[1]) in st and parts[1].startswith("x"):
            # a copy of a page register (kept across a loop back edge)
            st = dict(st)
            st[regname(parts[0])] = st[regname(parts[1])]
            return st
        kill = set()
        mm = MEM_RE.search(ops)
        if mm and (mm.group(3) or not ops.rstrip().endswith("]")):
            kill.add(regname(mm.group(1)))          # writeback
        if not m.startswith(NO_DEST):
            kill.add(regname(parts[0]))
            if m.startswith("ldp") and len(parts) > 1:
                kill.add(regname(parts[1]))
        if kill & set(st):
            st = {r: v for r, v in st.items() if r not in kill}
        return st

    TOP = None
    before = [TOP] * n
    # code reached only through a jump table starts with what reached the
    # last indirect branch (br) before it
    for entry in range(n):
        if before[entry] is not TOP:
            continue
        seed = {}
        for k in range(entry - 1, -1, -1):
            if insns[k][1] == "br" and before[k] is not TOP:
                seed = transfer(k, before[k])
                break
        before[entry] = seed
        work = [entry]
        while work:
            i = work.pop()
            out = transfer(i, before[i])
            for j in succ[i]:
                cur = before[j]
                new = dict(out) if cur is TOP else {r: v for r, v in cur.items() if out.get(r) == v}
                if cur is TOP or new != cur:
                    before[j] = new
                    work.append(j)
    return before


def normalise(insns, start, end, resolve, relocs=None, loh=None, reref=None, noreturn=None):
    """insns: [(addr, mnem, ops)] of one function. resolve(kind, value) ->
    ref. relocs: {addr: (type, ref)} for objects (ours), None for shipped.
    An object's own references without a relocation (prebuilt third-party
    archives branch to local code that way) become a position in it.
    loh (ours): {address of the instruction completing an adrp pair: address
    of the load/store using it} from the object's linker-optimisation hints
    that ld64 folds; reref(addr, extra) re-resolves the relocation at addr
    with extra added to its addend (None: keep the unfolded form)."""
    if resolve is None:
        resolve = lambda kind, t: ("scode", t)
    out = []
    page = {}
    states = page_states(insns, start, end, noreturn) if relocs is None else None
    folded = {}
    if loh:
        at = {a: (m, ops) for a, m, ops in insns}
        for mid, last in loh.items():
            if mid not in at or last not in at or relocs is None or mid not in relocs:
                continue
            mm = MEM_RE.search(at[last][1])
            dst = at[mid][1].split(",")[0]
            if not mm or mm.group(3) or regname(mm.group(1)) != regname(dst):
                continue
            first = at[last][1].split(",")[0].strip()
            if regname(first) == regname(dst) and at[last][0].startswith("st"):
                continue
            lm = at[last][0]
            res = reref(mid, int(mm.group(2), 0) if mm.group(2) else 0)
            if res is None:
                continue
            ref, align = res
            size = access_size(lm, first)
            # ld64 rewrites to adrp+ldr/str [page, #off] when the address is
            # a multiple of the access size, or a 4- or 8-byte load to a
            # literal load when it is 4-byte aligned (never a q register: the
            # shipped app has no 16-byte literal load); else it keeps the
            # address materialisation (adr) and the access through it
            ok = align % size == 0 or (lm.startswith("ld") and size in (4, 8) and align % 4 == 0)
            if ref[0] != "imp" and ok:
                folded[mid] = (last, ref)
        folded_last = {last: ref for last, ref in folded.values()}
    for k, (addr, m, ops) in enumerate(insns):
        if m == "nop":
            continue
        if states is not None:
            page = dict(states[k])
        if folded and addr in folded:
            continue
        if folded and addr in folded_last:
            mm = MEM_RE.search(ops)
            out.append((f"{m} {ops[:mm.start()]}[@]", folded_last[addr]))
            continue
        rel = relocs.get(addr) if relocs is not None else None
        if m == "adrp":
            reg = ops.split(",")[0]
            if relocs is None:
                page[reg] = branch_target(ops)
            continue
        if is_branch(m):
            if rel is not None:
                ref = rel[1]
                head = ops[:ops.rfind(",") + 1] if "," in ops else ""
                out.append((f"{m} {head}@", ref))
                continue
            t = branch_target(ops)
            head = ops[:ops.rfind(",") + 1] if "," in ops else ""
            if t is not None and start <= t < end:
                out.append((f"{m} {head}L{t - start:+#x}", None))
            elif t is not None:
                out.append((f"{m} {head}@", resolve("code", t)))
            else:
                out.append((f"{m} {ops}", None))
            continue
        if m == "adr" or (m.startswith("ldr") and "[" not in ops and "#" not in ops.split(",", 1)[-1]
                          and HEX_RE.search(ops.split(",", 1)[-1] or "")):
            # adr xD, T  /  ldr xD, T (literal)
            reg = ops.split(",")[0]
            if rel is not None:
                ref = rel[1]
            else:
                t = branch_target(ops)
                if t is not None and start <= t < end:
                    out.append((f"{m} {reg}, L{t - start:+#x}", None))
                    continue
                ref = resolve("data" if m == "adr" else "load", t)
            if m == "adr":
                out.append((f"adr {reg}, @", ref))
            elif ref[0] == "got":
                out.append((f"adr {reg}, @", ref[1]))
            else:
                out.append((f"{m} {reg}, [@]", ref))
            page.pop(regname(reg), None)
            continue
        # completion of an adrp pair
        if rel is not None and rel[0] in (R_PAGEOFF12, R_GOT_PAGEOFF12, R_TLVP_PAGEOFF12):
            ref = rel[1]
            dst = ops.split(",")[0]
            if m == "add":
                out.append((f"adr {dst}, @", ref))
            elif rel[0] == R_GOT_PAGEOFF12:
                out.append((f"adr {dst}, @", ref))
            else:
                mm = MEM_RE.search(ops)
                out.append((f"{m} {ops[:mm.start()]}[@]{mm.group(3)}" if mm else f"{m} {ops}", ref))
            continue
        if relocs is None and page:
            parts = [p.strip() for p in ops.split(",")]
            if m == "add" and len(parts) == 3 and parts[1] in page and parts[2].startswith("#"):
                t = page[parts[1]] + int(parts[2][1:], 0)
                out.append((f"adr {parts[0]}, @", resolve("data", t)))
                page.pop(regname(parts[0]), None)
                continue
            mm = MEM_RE.search(ops)
            if mm and mm.group(1) in page and not mm.group(3):
                t = page[mm.group(1)] + (int(mm.group(2), 0) if mm.group(2) else 0)
                ref = resolve("load", t)
                if ref[0] == "got":
                    out.append((f"adr {parts[0]}, @", ref[1]))
                else:
                    out.append((f"{m} {ops[:mm.start()]}[@]", ref))
                if regname(parts[0]) in page and not m.startswith("st"):
                    page.pop(regname(parts[0]), None)
                continue
        if page and ops:
            first = ops.split(",")[0]
            if regname(first) in page and not m.startswith(("st", "cmp", "cmn", "tst", "ccmp", "fcmp")):
                page.pop(regname(first), None)
        out.append((f"{m} {ops}", None))
    return out


# ---------------------------------------------------------------------------
# The shipped executable

CXXABI_TI = ("__ZTVN10__cxxabiv117__class_type_infoE",
             "__ZTVN10__cxxabiv120__si_class_type_infoE",
             "__ZTVN10__cxxabiv121__vmi_class_type_infoE")
JENKINS = re.compile(r"^/Users/buildserver/\.jenkins/workspace/[^/]+/")
SOURCE_EXT = (".c", ".cpp", ".cc", ".m", ".mm", ".h", ".hpp")

# Objective-C class name prefixes of the third-party SDKs linked into the app.
THIRD_PARTY_OBJC = [
    ("GoogleMobileAds", ("GAD", "GAM", "UMP")),
    ("Protobuf", ("GPB",)),
    ("Firebase/GoogleAppMeasurement", ("FIR", "APM", "GDT", "GUL", "FBL", "PodsDummy_", "nanopb", "PB")),
    ("AppsFlyer", ("AppsFlyer", "AFSDK", "AFSystem", "AFSD")),
    ("Backtrace", ("BT", "Backtrace", "PLCrash")),
]
# Classes of the app's own Objective-C layer (iOS port) in the shipped binary.
APP_OBJC = {"AppDelegate", "AudioController", "CiOSMovieView", "CiOSTextView",
            "CiOSWebView", "ConnectionDataDelegate", "SessionDataDelegate", "EAGLView",
            "FirebaseExtension", "KLBPlaygroundExtension", "LocationManagerImplement",
            "MovieManager", "SDKWrapper", "SKWPriceInfo", "ViewController",
            "BacktraceExtension", "AppsFlyerExtension"}


# C libraries linked prebuilt (no source in our build): name prefixes of the
# functions our code calls into them.
PREBUILT_C = [("_FT_", "FreeType"), ("_FTC_", "FreeType"), ("_cp", "Chipmunk2D (prebuilt)")]


def objc_origin(cls):
    if cls in APP_OBJC:
        return "app-objc"
    for lib, prefixes in THIRD_PARTY_OBJC:
        if cls.startswith(prefixes):
            return "third-party:" + lib
    return "objc:" + cls


class Shipped:
    def __init__(self, path):
        self.path = str(path)
        m = self.m = MachO(path)
        self.text = m.section("__TEXT", "__text")
        self.binds = m.binds()
        self.indirect = m.indirect_names()
        self.imports = set(s.name for s in m.symbols if (s.type & N_TYPE) == N_UNDF and not s.type & N_STAB)
        starts = sorted(set(a for a in m.func_starts() if self.text.addr <= a < self.text.end))
        self.starts = starts
        self.start_set = set(starts)
        self.ends = {a: (starts[i + 1] if i + 1 < len(starts) else self.text.end)
                     for i, a in enumerate(starts)}
        self.sect = {s.full: s for s in m.sections}
        self._load_objc()
        self._load_rtti()
        self._load_strings()
        self.insns = None
        self.mh_header = next((s.value for s in m.symbols if s.name == "__mh_execute_header"), 0x100000000)

    # -- Objective-C --
    def _ptr(self, addr):
        """Pointer stored at addr: rebased value, or None if bound/absent."""
        if addr in self.binds:
            return None
        return self.m.u64(addr)

    def _class_name(self, caddr):
        data = self.m.u64(caddr + 32)
        if data is None:
            return None
        ro = data & ~7
        np = self.m.u64(ro + 24)
        return self.m.cstr(np) if np else None

    def _methods(self, ml):
        out = []
        if not ml:
            return out
        flags, count = self.m.u32(ml), self.m.u32(ml + 4)
        es = flags & 0xFFFC
        rel = bool(flags & 0x80000000)
        for i in range(count):
            e = ml + 8 + i * es
            if rel:
                no, _, io = struct.unpack("<iii", self.m.read(e, 12))
                sel = self.m.cstr(self.m.u64(e + no))
                imp = e + 8 + io
            else:
                sel = self.m.cstr(self.m.u64(e))
                imp = self.m.u64(e + 16)
            out.append((sel, imp))
        return out

    def _load_objc(self):
        m = self.m
        self.objc_methods = []      # (sign, class, category, selector, imp)
        self.class_addr = {}        # class_t address -> name (both class and metaclass)
        self.ivar_names = {}        # __objc_ivar slot -> "Class.ivar"
        cl = m.section("__DATA", "__objc_classlist")
        for i in range(cl.size // 8 if cl else 0):
            c = m.u64(cl.addr + 8 * i)
            name = self._class_name(c)
            if name is None:
                continue
            self.class_addr[c] = name
            ro = m.u64(c + 32) & ~7
            for sel, imp in self._methods(m.u64(ro + 32)):
                self.objc_methods.append(("-", name, None, sel, imp))
            iv = m.u64(ro + 48)
            if iv:
                es, cnt = m.u32(iv), m.u32(iv + 4)
                for k in range(cnt):
                    e = iv + 8 + k * es
                    self.ivar_names[m.u64(e)] = f"{name}.{m.cstr(m.u64(e + 8))}"
            meta = m.u64(c)
            if meta and meta not in self.binds:
                self.class_addr[meta] = name
                mro = m.u64(meta + 32) & ~7
                for sel, imp in self._methods(m.u64(mro + 32)):
                    self.objc_methods.append(("+", name, None, sel, imp))
        cat = m.section("__DATA", "__objc_catlist")
        for i in range(cat.size // 8 if cat else 0):
            c = m.u64(cat.addr + 8 * i)
            cname = m.cstr(m.u64(c))
            if c + 8 in self.binds:
                cls = self.binds[c + 8][0].replace("_OBJC_CLASS_$_", "")
            else:
                cls = self.class_addr.get(m.u64(c + 8), "?")
            for off, sign in ((16, "-"), (24, "+")):
                for sel, imp in self._methods(m.u64(c + off)):
                    self.objc_methods.append((sign, cls, cname, sel, imp))
        self.imp_info = {}
        for sign, cls, cat, sel, imp in self.objc_methods:
            self.imp_info.setdefault(imp, (sign, cls, cat, sel))

    # -- C++ RTTI and vtables --
    def _load_rtti(self):
        m = self.m
        self.typeinfo = {}          # typeinfo address -> name ("12CiOSPlatform")
        for addr, (sym, add) in self.binds.items():
            if sym in CXXABI_TI:
                np = m.u64(addr + 8)
                if np is None:
                    continue
                name = m.cstr(np & ~(1 << 63))
                if name:
                    self.typeinfo[addr] = name
        self.tname_addr = {}
        for t, n in self.typeinfo.items():
            self.tname_addr[m.u64(t + 8) & ~(1 << 63)] = n
        self.vtables = {}           # name -> vtable start (offset-to-top word)
        self.vt_extent = []         # (start, end, name)
        dsects = [s for s in m.sections if s.seg == "__DATA" and s.name in ("__const", "__data")]
        for s in dsects:
            raw = m.data[s.offset:s.offset + s.size]
            words = struct.unpack(f"<{s.size // 8}Q", raw[:s.size // 8 * 8])
            for i, w in enumerate(words):
                if w in self.typeinfo and i > 0 and words[i - 1] == 0 and (s.addr + 8 * i - 8) not in self.binds:
                    start = s.addr + 8 * i - 8
                    if start in self.typeinfo or (start - 8) in self.typeinfo:
                        continue
                    nxt = s.addr + 8 * i + 8
                    if not self._is_slot(nxt):
                        continue
                    name = self.typeinfo[w]
                    if name in self.vtables:
                        continue
                    self.vtables[name] = start
        for name, start in self.vtables.items():
            self.vt_extent.append((start, start + 16 + 8 * self.vt_slots(name)[0], name))
        self.vt_extent.sort()

    def _is_slot(self, addr):
        if addr in self.binds:
            return True
        v = self.m.u64(addr)
        return v is not None and self.text.addr <= v < self.text.end

    def vt_slots(self, name):
        """(primary slot count, [slot values]) of a shipped vtable."""
        start = self.vtables[name]
        a, vals = start + 16, []
        while self._is_slot(a) and not (a in self.typeinfo):
            vals.append(("imp", self.binds[a][0]) if a in self.binds else ("sfn", self.m.u64(a)))
            a += 8
        return len(vals), vals

    def vt_group_word(self, name, off):
        a = self.vtables[name] + off
        if a in self.binds:
            return ("imp", self.binds[a][0])
        return ("raw", self.m.u64(a))

    # -- strings --
    def _load_strings(self):
        m = self.m
        self.cstrings = {}
        s = m.section("__TEXT", "__cstring")
        raw = m.data[s.offset:s.offset + s.size]
        p = 0
        while p < len(raw):
            e = raw.find(b"\0", p)
            if e < 0:
                e = len(raw)
            self.cstrings[s.addr + p] = raw[p:e].decode("utf-8", "replace")
            p = e + 1
        self.cstring_set = set(self.cstrings.values())
        self.cstring_addr = {}
        for addr, text in self.cstrings.items():
            self.cstring_addr.setdefault(text, addr)

    def cstring_align(self, text, off=0):
        """Largest power of two (up to 4096) the shipped address of the C
        string text, plus off, is a multiple of; None if shipped lacks it."""
        addr = self.cstring_addr.get(text)
        if addr is None:
            return None
        v, a = addr + off, 4096
        while a > 1 and v % a:
            a >>= 1
        return a

    def cfstring(self, addr):
        sp = self.m.u64(addr + 16)
        if sp is None:
            return None
        flags = self.m.u64(addr + 8)
        if flags is not None and flags & 0xFF == 0xD0:     # UTF-16 (__ustring)
            n = self.m.u64(addr + 24) or 0
            b = self.m.read(sp, 2 * n) or b""
            return b.decode("utf-16-le", "replace")
        return self.m.cstr(sp)

    # -- references --
    def resolve(self, kind, addr):
        if addr is None:
            return ("sdata", 0)
        s = self.m.section_at(addr)
        if s is None:
            return ("sdata", addr)
        n = s.full
        if n == "__TEXT,__stubs":
            return ("imp", self.indirect.get(addr - (addr - s.addr) % s.r2, "?"))
        if n == "__TEXT,__text":
            return ("sfn", addr) if addr in self.start_set else ("scode", addr)
        if n == "__DATA,__got":
            if kind == "load":
                if addr in self.binds:
                    return ("got", ("imp", self.binds[addr][0]))
                if addr in self.indirect:
                    nm = self.indirect[addr]
                    if nm in self.imports:
                        return ("got", ("imp", nm))
                return ("got", self.resolve("data", self.m.u64(addr)))
            return ("sdata", addr)
        if n == "__TEXT,__cstring":
            return ("str", self.m.cstr(addr))
        if n == "__DATA,__cfstring":
            return ("cfstr", self.cfstring(addr - (addr - s.addr) % 32))
        if n == "__DATA,__objc_selrefs":
            return ("sel", self.m.cstr(self.m.u64(addr)))
        if n in ("__DATA,__objc_classrefs", "__DATA,__objc_superrefs"):
            if addr in self.binds:
                b = self.binds[addr][0]
                if b.startswith("_OBJC_METACLASS_$_"):
                    return ("mcls", b[18:])
                return ("cls", b.replace("_OBJC_CLASS_$_", ""))
            c = self.m.u64(addr)
            nm = self.class_addr.get(c, f"{c:#x}")
            meta = c is not None and self.m.u64(c + 32) is not None and \
                self.m.u32((self.m.u64(c + 32) or 0) & ~7) is not None and \
                self.m.u32(self.m.u64(c + 32) & ~7) & 1
            return ("mcls" if meta else "cls", nm)
        if n == "__DATA,__objc_ivar":
            return ("ivar", self.ivar_names.get(addr, f"{addr:#x}"))
        if addr in self.typeinfo:
            return ("ti", self.typeinfo[addr])
        if addr in self.tname_addr:
            return ("tn", self.tname_addr[addr])
        if addr in self.class_addr:
            return ("cls", self.class_addr[addr])
        i = bisect.bisect_right(self.vt_extent, (addr, float("inf"), "")) - 1
        if i >= 0:
            st, en, nm = self.vt_extent[i]
            if st <= addr < en:
                return ("vt", nm, addr - st, addr)
        return ("sdata", addr)

    # -- code --
    def load_code(self):
        if self.insns is not None:
            return
        dis = disassemble(self.path, ["--section=__text"])
        insns = dis["__TEXT,__text"]
        self.insns = insns
        self.index = {}
        starts = self.starts
        j = 0
        for i, (a, _, _) in enumerate(insns):
            if j < len(starts) and a == starts[j]:
                self.index[a] = i
                j += 1
            elif j < len(starts) and a > starts[j]:
                while j < len(starts) and starts[j] < a:
                    j += 1
                if j < len(starts) and a == starts[j]:
                    self.index[a] = i
                    j += 1

    def func_insns(self, a):
        i = self.index[a]
        end = self.ends[a]
        out = []
        while i < len(self.insns) and self.insns[i][0] < end:
            out.append(self.insns[i])
            i += 1
        return out

    def noreturn(self, a):
        """True if the function at a can never return: no ret, no indirect
        or outward branch, and it ends in a trap (clang's `brk #1` after a
        noreturn call)."""
        cache = self.__dict__.setdefault("_noreturn", {})
        r = cache.get(a)
        if r is None:
            r = False
            if a in self.ends and a in self.index:
                ins = self.func_insns(a)
                end = self.ends[a]
                r = bool(ins) and ins[-1][1] == "brk"
                for _, m, ops in ins:
                    if not r:
                        break
                    if m.startswith(("ret", "br")) and m not in ("brk",):
                        r = False
                    elif is_branch(m) and m not in ("bl", "blr"):
                        t = branch_target(ops)
                        if t is None or not (a <= t < end):
                            r = False
            cache[a] = r
        return r

    def norm(self, a):
        return normalise(self.func_insns(a), a, self.ends[a], self.resolve,
                         noreturn=self.noreturn)


# ---------------------------------------------------------------------------
# Our objects

class OurFunc:
    __slots__ = ("fid", "name", "unit", "units", "obj", "sect", "start", "end",
                 "weak", "ext", "order", "insns", "norm", "aliases")


def _skip_name(n):
    return n.startswith(("ltmp", "l_", "L", "lCPI", "lJTI")) or n == ""


def _load_one(args):
    path, unit = args
    m = MachO(path)
    dis = disassemble(path)
    return unit, path, m, dis


class Ours:
    def __init__(self, objdir, jobs=None):
        self.objdir = Path(objdir)
        self.cstring_align = None             # set by build(): shipped C string alignment
        paths = sorted(self.objdir.rglob("*.o"))
        order = self._unit_order()
        items = [(p, p.relative_to(self.objdir).as_posix()[:-2]) for p in paths]
        items.sort(key=lambda x: (order.get(x[1], 1 << 30), x[1]))
        with concurrent.futures.ThreadPoolExecutor(jobs or os.cpu_count()) as ex:
            loaded = list(ex.map(_load_one, items))
        self.objs = []
        self.funcs = {}                       # fid -> OurFunc
        self.globals = {}                     # name -> (obj index, Symbol)
        self.commons = {}                     # name -> size of common symbols
        self.unit_funcs = collections.defaultdict(list)
        self.dupes = collections.defaultdict(list)
        for oi, (unit, path, m, dis) in enumerate(loaded):
            o = {"unit": unit, "path": str(path), "m": m, "dis": dis, "relocs": {},
                 "symaddr": {}, "funcs_at": {}}
            self.objs.append(o)
            for s in m.symbols:
                if s.defined and s.external and not _skip_name(s.name):
                    prev = self.globals.get(s.name)
                    if prev is None or (prev[1].weak and not s.weak):
                        self.globals[s.name] = (oi, s)
                elif ((s.type & N_TYPE) == N_UNDF and s.external and s.value
                        and not s.type & N_STAB):
                    # a C tentative definition (`int x;`): a common symbol,
                    # undefined with its size as value; ld64 defines it in
                    # __DATA,__common, so it is our data, not an import
                    self.commons.setdefault(s.name, s.value)
        for oi, o in enumerate(self.objs):
            self._index_obj(oi, o)
        self.res_cache = {}

    def _unit_order(self):
        # the link order decides which copy of a weak (inline) function ld64
        # keeps: the first object defining it; take it from our link's file
        # list when there is one, else from the compile order
        lst = self.objdir.parent / "link" / "objects.LinkFileList"
        if lst.exists():
            order = {}
            for line in lst.read_text().splitlines():
                k = line.find("/objects/")
                if k >= 0 and line.endswith(".o"):
                    order.setdefault(line[k + 9:-2], len(order))
            if order:
                return order
        res = self.objdir.parent / "results.json"
        if res.exists():
            try:
                rs = json.loads(res.read_text())["results"]
                return {r["unit"]: i for i, r in enumerate(rs)}
            except Exception:
                pass
        return {}

    def _index_obj(self, oi, o):
        m = o["m"]
        unit = o["unit"]
        bysect = collections.defaultdict(list)
        for s in m.symbols:
            if s.defined:
                bysect[s.sect].append(s)
        o["bysect"] = {}
        o["defs"] = {s.name: s for s in m.symbols if s.defined}
        for sect, syms in bysect.items():
            syms.sort(key=lambda s: (s.value, _skip_name(s.name), not s.external))
            o["bysect"][sect] = syms
            for s in syms:
                o["symaddr"].setdefault((sect, s.value), s)
        for sec in m.sections:
            if not sec.is_code:
                continue
            insns = o["dis"].get(sec.full, [])
            syms = [s for s in o["bysect"].get(sec.index, []) if not _skip_name(s.name)]
            starts = sorted(set(s.value for s in syms))
            # relocations
            rel = {}
            rl = m.relocations(sec)
            for i, (addr, sym, pcrel, ln, ext, ty) in enumerate(rl):
                if ty == R_ADDEND:
                    continue
                addend = 0
                if i > 0 and rl[i - 1][5] == R_ADDEND and rl[i - 1][0] == addr:
                    v = rl[i - 1][1]
                    addend = v - (1 << 24) if v & 0x800000 else v
                a = sec.addr + addr
                rel[a] = (ty, ext, sym, addend)
            o["relocs"][sec.index] = rel
            ii = 0
            for k, st in enumerate(starts):
                en = starts[k + 1] if k + 1 < len(starts) else sec.end
                names = [s for s in syms if s.value == st]
                primary = next((s for s in names if s.external), names[0])
                fid = primary.name if primary.external else f"{unit}:{primary.name}"
                while ii < len(insns) and insns[ii][0] < st:
                    ii += 1
                jj = ii
                while jj < len(insns) and insns[jj][0] < en:
                    jj += 1
                o["funcs_at"][(sec.index, st)] = fid
                if fid in self.funcs:
                    self.funcs[fid].units.append(unit)
                    self.dupes[fid].append(unit)
                    continue
                f = OurFunc()
                f.fid, f.name, f.unit, f.units, f.obj = fid, primary.name, unit, [unit], oi
                f.sect, f.start, f.end = sec.index, st, en
                f.weak, f.ext = primary.weak, primary.external
                f.insns = insns[ii:jj]
                f.norm = None
                f.aliases = [s.name for s in names if s is not primary]
                f.order = len(self.unit_funcs[unit])
                self.funcs[fid] = f
                self.unit_funcs[unit].append(fid)

    # -- references --
    def sym_at(self, oi, sect, addr):
        """Symbol containing addr in section sect of object oi (and offset)."""
        syms = self.objs[oi]["bysect"].get(sect, [])
        best = None
        for s in syms:
            if s.value <= addr:
                if best is None or s.value > best.value or (s.value == best.value and _skip_name(best.name) and not _skip_name(s.name)):
                    best = s
            else:
                break
        return best

    def data_reloc(self, oi, addr):
        """(target symbol name, addend) of an 8-byte pointer at addr in object oi."""
        m = self.objs[oi]["m"]
        sec = m.section_at(addr)
        key = ("dr", oi, sec.index)
        if key not in self.res_cache:
            d = {}
            for (a, sym, pcrel, ln, ext, ty) in m.relocations(sec):
                if ty != R_UNSIGNED:
                    continue
                aa = sec.addr + a
                val = m.u64(aa) if ln == 3 else m.u32(aa)
                if ext:
                    d[aa] = ("sym", m.symbols[sym].name, val)
                else:
                    d[aa] = ("addr", sym, val)
            self.res_cache[key] = d
        return self.res_cache[key].get(addr)

    def resolve_name(self, oi, name, addend=0):
        key = (oi, name, addend)
        r = self.res_cache.get(key)
        if r is None:
            r = self._resolve_name(oi, name, addend)
            self.res_cache[key] = r
        return r

    def _resolve_name(self, oi, name, addend):
        o = self.objs[oi]
        m = o["m"]
        sym = o["defs"].get(name)
        if sym is None:
            g = self.globals.get(name)
            if g is None and name in self.commons:
                return ("data", name, addend)
            if g is None:
                # not defined by any of our objects: imported, or something
                # we lack. Only Objective-C class names are made symbolic.
                if name.startswith(("_OBJC_CLASS_$_", "_OBJC_METACLASS_$_")):
                    return self._special(name, addend)
                return ("imp", name) if not addend else ("imp", name, addend)
            oi, sym = g
            o, m = self.objs[oi], self.objs[oi]["m"]
        return self.resolve_addr(oi, sym.sect, sym.value + addend, sym)

    def _special(self, name, addend):
        if name.startswith("_OBJC_CLASS_$_"):
            return ("cls", name[14:])
        if name.startswith("_OBJC_METACLASS_$_"):
            return ("mcls", name[18:])
        if name.startswith("__ZTV"):
            return ("vt", name[5:], addend)
        if name.startswith("__ZTI"):
            return ("ti", name[5:])
        if name.startswith("__ZTS"):
            return ("tn", name[5:])
        return None

    def resolve_addr(self, oi, sect, addr, sym=None):
        o = self.objs[oi]
        m = o["m"]
        sec = m.sections[sect - 1]
        if sym is None or sym.sect != sect:
            sym = self.sym_at(oi, sect, addr)
        off = addr - (sym.value if sym else sec.addr)
        n = sec.full
        if sec.is_code:
            fid = o["funcs_at"].get((sect, addr))
            if fid:
                return ("fn", fid)
            # inside a function
            base = None
            for (sx, st), f in o["funcs_at"].items():
                if sx == sect and st <= addr and (base is None or st > base[0]):
                    base = (st, f)
            if base:
                return ("code", base[1], addr - base[0])
            return ("data", f"{o['unit']}:{n}", addr - sec.addr)
        if sec.type == S_CSTRING_LITERALS and sec.name == "__cstring":
            return ("str", m.cstr(addr))
        if sec.type == S_CSTRING_LITERALS:
            return ("str", m.cstr(addr))
        if sec.type in (S_4BYTE_LITERALS, S_8BYTE_LITERALS, S_16BYTE_LITERALS):
            size = {S_4BYTE_LITERALS: 4, S_8BYTE_LITERALS: 8, S_16BYTE_LITERALS: 16}[sec.type]
            return ("lit", m.read(addr, size).hex())
        if n == "__DATA,__cfstring":
            r = self.data_reloc(oi, addr - (addr - sec.addr) % 32 + 16)
            if r:
                return ("cfstr", self._str_of(oi, r))
        if n == "__DATA,__objc_selrefs":
            r = self.data_reloc(oi, addr)
            if r:
                return ("sel", self._str_of(oi, r))
        if n in ("__DATA,__objc_classrefs", "__DATA,__objc_superrefs"):
            r = self.data_reloc(oi, addr)
            if r and r[0] == "sym":
                sp = self._special(r[1], 0)
                if sp:
                    return sp
        if sym is not None:
            sp = self._special(sym.name, off)
            if sp:
                return sp
            if sym.name.startswith("_OBJC_IVAR_$_"):
                return ("ivar", sym.name[13:])
            did = sym.name if sym.external else f"{o['unit']}:{sym.name}"
            return ("data", did, off)
        return ("data", f"{o['unit']}:{n}", addr - sec.addr)

    def _str_of(self, oi, r):
        m = self.objs[oi]["m"]
        if r[0] == "sym":
            res = self.resolve_name(oi, r[1], r[2])
            return res[1] if res[0] == "str" else str(res)
        return m.cstr(r[2])

    def data_info(self, did):
        """(bytes or None, size) of one of our data symbols; bytes is None
        when the symbol is zerofill or holds relocations (pointers)."""
        key = ("di", did)
        if key in self.res_cache:
            return self.res_cache[key]
        r = (None, 0)
        if ":" in did and not did.startswith("_"):
            unit, name = did.split(":", 1)
            cands = [i for i, o in enumerate(self.objs) if o["unit"] == unit]
        else:
            g = self.globals.get(did)
            cands = [g[0]] if g else []
            name = did
            if g is None and did in self.commons:
                cands = []
                r = (None, self.commons[did])
        for oi in cands:
            o = self.objs[oi]
            m = o["m"]
            s = o["defs"].get(name)
            if s is None:
                continue
            sec = m.sections[s.sect - 1]
            syms = o["bysect"][s.sect]
            nxt = next((t.value for t in syms if t.value > s.value), sec.end)
            size = nxt - s.value
            if sec.type in ZEROFILL_TYPES:
                r = (None, size)
                break
            if any(s.value <= sec.addr + ra < nxt for (ra, *_x) in m.relocations(sec)):
                r = (None, size)
                break
            r = (m.read(s.value, size), size)
            break
        self.res_cache[key] = r
        return r

    def data_pointers(self, did):
        """{offset: ref} of the 8-byte pointers inside one of our data
        symbols (resolve_name refs: ("fn", fid), ...)."""
        key = ("dp", did)
        if key in self.res_cache:
            return self.res_cache[key]
        out = {}
        if ":" in did and not did.startswith("_"):
            unit, name = did.split(":", 1)
            cands = [i for i, o in enumerate(self.objs) if o["unit"] == unit]
        else:
            g = self.globals.get(did)
            cands = [g[0]] if g else []
            name = did
            if g is None and did in self.commons:
                cands = []
                r = (None, self.commons[did])
        for oi in cands:
            o = self.objs[oi]
            s = o["defs"].get(name)
            if s is None:
                continue
            m = o["m"]
            sec = m.sections[s.sect - 1]
            if sec.type in ZEROFILL_TYPES:
                break
            nxt = next((t.value for t in o["bysect"][s.sect] if t.value > s.value), sec.end)
            for a in range(s.value, nxt - 7, 8):
                r = self.data_reloc(oi, a)
                if r is not None and r[0] == "sym":
                    out[a - s.value] = self.resolve_name(oi, r[1], r[2])
            break
        self.res_cache[key] = out
        return out

    def func_relocs(self, f):
        """{addr: (reloc type, ref)} for the instructions of f."""
        o = self.objs[f.obj]
        rel = o["relocs"][f.sect]
        m = o["m"]
        out = {}
        for a, _, _ in f.insns:
            r = rel.get(a)
            if r is None:
                continue
            ty, ext, sym, addend = r
            if ext:
                ref = self.resolve_name(f.obj, m.symbols[sym].name, addend)
            else:
                ref = ("data", f"{o['unit']}:sect{sym}", addend)
            out[a] = (ty, ref)
        return out

    def sym_align(self, oi, name, off):
        """Largest power of two the final address of name+off is known to be
        a multiple of (from its section's alignment and its place in it)."""
        sym = self.objs[oi]["defs"].get(name)
        if sym is None:
            g = self.globals.get(name)
            if g is None:
                return 1
            oi, sym = g
        sec = self.objs[oi]["m"].sections[sym.sect - 1]
        a = 1 << sec.align
        v = sym.value - sec.addr + off
        while a > 1 and v % a:
            a >>= 1
        return a

    def obj_loh(self, oi):
        """{completing instruction: using load/store} of the object's foldable
        linker-optimisation hints."""
        o = self.objs[oi]
        if "loh" not in o:
            o["loh"] = {args[1]: args[2] for kind, args in o["m"].loh
                        if kind in LOH_FOLD and len(args) == 3}
        return o["loh"]

    def get_norm(self, f):
        if f.norm is None:
            o = self.objs[f.obj]
            rel = o["relocs"][f.sect]

            def reref(a, extra):
                ty, ext, sym, addend = rel[a]
                if not ext:
                    return None
                name = o["m"].symbols[sym].name
                ref = self.resolve_name(f.obj, name, addend + extra)
                align = self.sym_align(f.obj, name, addend + extra)
                # a C string's final address is decided by ld64's merging of
                # all __cstring sections, not by its place in our object: when
                # shipped has the same string, its address is the one ld64 saw
                if ref is not None and ref[0] == "str" and self.cstring_align is not None:
                    sa = self.cstring_align(ref[1])
                    if sa is not None:
                        align = sa
                return ref, align
            loh = self.obj_loh(f.obj)
            loh = {a: b for a, b in loh.items() if f.start <= a < f.end}
            norm = normalise(f.insns, f.start, f.end, None, self.func_relocs(f), loh, reref)
            # a reference to the function itself is a position in it, as the
            # linked code shows it
            fixed = []
            for t, r in norm:
                if r is not None and "@" in t and (r == ("fn", f.fid) or (
                        r[0] == "code" and r[1] == f.fid)):
                    off = r[2] if r[0] == "code" else 0
                    t, r = t.replace("@", f"L{off:+#x}", 1), None
                fixed.append((t, r))
            f.norm = fixed
        return f.norm

    def cstrings(self):
        """{string: set(units)} of the __TEXT,__cstring sections."""
        out = collections.defaultdict(set)
        for o in self.objs:
            m = o["m"]
            s = m.section("__TEXT", "__cstring")
            if not s:
                continue
            raw = m.data[s.offset:s.offset + s.size]
            for part in raw.split(b"\0")[:-1]:
                out[part.decode("utf-8", "replace")].add(o["unit"])
        return out

    def vtables(self):
        """{class: (obj index, symbol, size, {offset: ref})} of our vtables."""
        out = {}
        for oi, o in enumerate(self.objs):
            m = o["m"]
            for sect, syms in o["bysect"].items():
                for k, s in enumerate(syms):
                    if not s.name.startswith("__ZTV") or s.name[5:] in out:
                        continue
                    sec = m.sections[sect - 1]
                    nxt = next((t.value for t in syms[k + 1:] if t.value > s.value), sec.end)
                    slots = {}
                    for off in range(0, nxt - s.value, 8):
                        r = self.data_reloc(oi, s.value + off)
                        if r and r[0] == "sym":
                            slots[off] = self.resolve_name(oi, r[1], 0)
                        elif r:
                            slots[off] = ("raw", r[2])
                        else:
                            slots[off] = ("raw", m.u64(s.value + off))
                    out[s.name[5:]] = (oi, s, nxt - s.value, slots)
        return out


# ---------------------------------------------------------------------------
# Pairing

OBJC_RE = re.compile(r"^([+-])\[(\S+?)(?:\((\S*)\))? (.+)\]$")
REFKIND = {"fn": "F", "sfn": "F", "code": "C", "scode": "C",
           "data": "D", "sdata": "D", "lit": "D"}
STRONG = ("objc", "vtable", "string", "call", "caller", "data")   # methods that are not guesses


class Comparer:
    def __init__(self, S, O, log=print):
        self.S, self.O, self.log = S, O, log
        self.o2s, self.s2o, self.how = {}, {}, {}
        self.conflicts = []
        self.rejected = set()
        self.dvotes = collections.defaultdict(collections.Counter)
        self.dpairs = {}
        self.our_ti_off = {}
        self.snorm = {}
        self.align = {}
        self.named_imports = {}           # shipped addr -> our undefined name (callee we lack)
        self.result = {}

    # -- helpers --
    def shipped_norm(self, a):
        n = self.snorm.get(a)
        if n is None:
            n = self.snorm[a] = self.S.norm(a)
        return n

    def callgraph(self):
        """Function references (calls, tail calls, address-taken) both ways."""
        self.o_refs = {fid: set(r[1] for _, r in self.O.get_norm(f) if r is not None and r[0] == "fn")
                       for fid, f in self.O.funcs.items()}
        self.s_refs = {a: set(r[1] for _, r in self.shipped_norm(a) if r is not None and r[0] == "sfn")
                       for a in self.S.starts}
        self.o_callers = collections.defaultdict(set)
        for f, rs in self.o_refs.items():
            for g in rs:
                self.o_callers[g].add(f)
        self.s_callers = collections.defaultdict(set)
        for a, rs in self.s_refs.items():
            for b in rs:
                self.s_callers[b].add(a)

    def evidence(self, fid, a):
        """(confirmations, contradictions) from paired callers: a paired
        caller of fid whose twin also references a confirms; one whose twin
        does not reference a contradicts (and the same from shipped's side).
        Inlining differences also produce contradictions."""
        yes = no = 0
        for c in self.o_callers.get(fid, ()):
            t = self.o2s.get(c)
            if t is not None and c != fid:
                if a in self.s_refs.get(t, ()):
                    yes += 1
                else:
                    no += 1
        for c in self.s_callers.get(a, ()):
            t = self.s2o.get(c)
            if t is not None and c != a and fid not in self.o_refs.get(t, ()):
                no += 1
        return yes, no

    def pair(self, fid, a, how, check=False):
        if fid in self.o2s or a in self.s2o:
            return False
        if check:
            # Paired callers that disagree are inlining differences when the
            # bodies have the same shape, and a mispair sign when they do not.
            yes, no = self.evidence(fid, a)
            if no and no >= yes and self.classify(fid, a)["class"] == "length":
                self.rejected.add((how, fid, a, yes, no))
                return False
        self.o2s[fid] = a
        self.s2o[a] = fid
        self.how[fid] = how
        return True

    def accept(self, votes, how):
        """votes: {fid: Counter(addr)}. Pair fid with its leading candidate
        when that candidate has more than twice the votes of the runner-up,
        and fid leads the votes for the candidate in the same way."""
        back = collections.defaultdict(collections.Counter)
        for fid, c in votes.items():
            if fid in self.o2s:
                continue
            for a, n in c.items():
                if a not in self.s2o:
                    back[a][fid] += n
        def leader(c):
            top = c.most_common(2)
            if not top:
                return None
            if len(top) == 2 and top[0][1] <= 2 * top[1][1]:
                return None
            return top[0][0]
        n = 0
        for fid, c in votes.items():
            if fid in self.o2s:
                continue
            c = collections.Counter({a: k for a, k in c.items() if a not in self.s2o})
            if not c:
                continue
            a = leader(c)
            if a is None:
                self.conflicts.append((how, fid, sorted(c)))
                continue
            if leader(back[a]) != fid:
                self.conflicts.append((how, a, sorted(back[a])))
                continue
            n += self.pair(fid, a, how, check=how not in ("objc", "vtable"))
        return n

    # -- anchors --
    def anchor_objc(self):
        ship = {}
        for sign, cls, cat, sel, imp in self.S.objc_methods:
            ship.setdefault((sign, cls, sel), set()).add(imp)
        votes = {}
        for fid, f in self.O.funcs.items():
            m = OBJC_RE.match(f.name)
            if not m:
                continue
            k = (m.group(1), m.group(2), m.group(4))
            if k in ship and len(ship[k]) == 1:
                votes[fid] = collections.Counter(ship[k])
        return self.accept(votes, "objc")

    def anchor_vtables(self):
        S, O = self.S, self.O
        ours = O.vtables()
        self.our_vtables = ours
        self.our_ti_off = {}
        for cls, (oi, sym, size, slots) in ours.items():
            t = next((off for off, r in sorted(slots.items()) if r[0] == "ti" and r[1] == cls), None)
            if t is not None:
                self.our_ti_off[cls] = t
        strong, weak = {}, {}
        self.vt_report = []
        for cls, (oi, sym, size, slots) in sorted(ours.items()):
            if cls not in S.vtables:
                self.vt_report.append((cls, O.objs[oi]["unit"], (size - 16) // 8, None, "not in shipped"))
                continue
            n_s, _ = S.vt_slots(cls)
            n_o = 0
            first = self.our_ti_off.get(cls, 8) + 8
            base = self.vt_base(cls)
            for off in range(first, size, 8):
                if slots.get(off, ("raw", 1))[0] in ("fn", "imp"):
                    n_o += 1
                else:
                    break
            same = n_o == n_s
            self.vt_report.append((cls, O.objs[oi]["unit"], n_o, n_s, "same" if same else "differs"))
            for off, ref in slots.items():
                if off < first or ref[0] != "fn" or base is None:
                    continue
                w = S.vt_group_word(cls, base + off - S.vtables[cls])
                if w[0] == "raw" and w[1] in S.start_set:
                    (strong if same else weak).setdefault(ref[1], collections.Counter())[w[1]] += 1
        n = self.accept(strong, "vtable")
        for fid in list(weak):
            if fid in strong:
                del weak[fid]
        n += self.accept(weak, "vtable?")
        return n

    def ref_sets(self, norm, kinds=("str", "cfstr")):
        return set(r for _, r in norm if r is not None and r[0] in kinds)

    def anchor_strings(self):
        so, ss = collections.defaultdict(set), collections.defaultdict(set)
        for fid, f in self.O.funcs.items():
            for r in self.ref_sets(self.O.get_norm(f)):
                so[r].add(fid)
        for a in self.S.starts:
            for r in self.ref_sets(self.shipped_norm(a)):
                ss[r].add(a)
        self.str_users_o, self.str_users_s = so, ss
        votes = {}
        for r, fs in so.items():
            if len(fs) == 1 and len(ss.get(r, ())) == 1:
                fid = next(iter(fs))
                votes.setdefault(fid, collections.Counter())[next(iter(ss[r]))] += 1
        return self.accept(votes, "string")

    # -- propagation --
    def tokens(self, norm, ours):
        toks, refs = [], []
        imports = self.S.imports
        for t, r in norm:
            if r is None:
                continue
            k = r[0]
            if k == "imp" and ours and r[1] not in imports:
                k2 = "F"
            else:
                k2 = REFKIND.get(k)
            toks.append(t + "|" + (k2 if k2 else repr(r)))
            refs.append(r)
        return toks, refs

    def aligned(self, fid, a):
        key = (fid, a)
        if key in self.align:
            return self.align[key]
        to, ro = self.tokens(self.O.get_norm(self.O.funcs[fid]), True)
        ts, rs = self.tokens(self.shipped_norm(a), False)
        sm = difflib.SequenceMatcher(None, to, ts, autojunk=False)
        out = []
        for i, j, n in sm.get_matching_blocks():
            for k in range(n):
                if to[i + k][-1] in "FCD" and to[i + k][-2] == "|":
                    out.append((ro[i + k], rs[j + k]))
        self.align[key] = out
        return out

    def propagate(self):
        total = 0
        while True:
            votes = {}
            for fid, a in list(self.o2s.items()):
                for ro, rs in self.aligned(fid, a):
                    if ro[0] == "fn" and rs[0] == "sfn":
                        if ro[1] not in self.o2s and rs[1] not in self.s2o:
                            votes.setdefault(ro[1], collections.Counter())[rs[1]] += 1
                    elif ro[0] == "imp" and rs[0] == "sfn":
                        self.named_imports.setdefault(rs[1], collections.Counter())[ro[1]] += 1
            n = self.accept(votes, "call")
            total += n
            if not n:
                break
        return total

    def guess_order(self):
        S, O = self.S, self.O
        sidx = {a: i for i, a in enumerate(S.starts)}
        n = 0
        for unit, fids in O.unit_funcs.items():
            paired = [(i, self.o2s[f]) for i, f in enumerate(fids) if f in self.o2s]
            for (i1, a1), (i2, a2) in zip(paired, paired[1:]):
                if a2 <= a1 or i2 - i1 < 2:
                    continue
                between_o = fids[i1 + 1:i2]
                between_s = S.starts[sidx[a1] + 1:sidx[a2]]
                if len(between_o) != len(between_s):
                    continue
                if any(a in self.s2o for a in between_s):
                    continue
                for f, a in zip(between_o, between_s):
                    n += self.pair(f, a, "order", check=True)
        return n

    def shape_key(self, norm, ours):
        parts = []
        for t, r in norm:
            if r is None:
                parts.append(t)
                continue
            k = r[0]
            if k == "fn":
                rr = ("P", r[1]) if r[1] in self.o2s else ("F",)
            elif k == "sfn":
                rr = ("P", self.s2o[r[1]]) if r[1] in self.s2o else ("F",)
            elif k in ("data", "sdata", "lit", "code", "scode"):
                rr = ("D",)
            elif k == "imp" and ours and r[1] not in self.S.imports:
                rr = ("F",)
            else:
                rr = r
            parts.append((t, rr))
        return hashlib.sha1(repr(parts).encode()).hexdigest()

    def guess_shape(self, min_len=4):
        ko, ks = collections.defaultdict(list), collections.defaultdict(list)
        for fid, f in self.O.funcs.items():
            if fid not in self.o2s and len(f.insns) >= min_len:
                ko[self.shape_key(self.O.get_norm(f), True)].append(fid)
        for a in self.S.starts:
            # a shipped function our paired code calls by an import name
            # (prebuilt FreeType/Chipmunk, compiler-rt) is not ours
            if a not in self.s2o and a not in self.named_imports:
                ks[self.shape_key(self.shipped_norm(a), False)].append(a)
        n = 0
        for k, fs in ko.items():
            if len(fs) == 1 and len(ks.get(k, ())) == 1:
                n += self.pair(fs[0], ks[k][0], "shape", check=True)
        return n

    def run_pairing(self):
        log = self.log
        self.callgraph()
        log(f"objc anchors: {self.anchor_objc()}")
        log(f"vtable anchors: {self.anchor_vtables()}")
        log(f"string anchors: {self.anchor_strings()}")
        log(f"call-graph propagation: {self.propagate()}")
        for rnd in range(3):
            a = self.guess_order()
            b = self.propagate()
            c = self.guess_shape()
            d = self.propagate()
            log(f"guess round {rnd + 1}: order {a}, +call {b}, shape {c}, +call {d}")
            if not (a or b or c or d):
                break

    def vt_base(self, cls):
        """Shipped address of the start of our vtable symbol for cls. Our
        symbol may begin with virtual-base offsets, so it is placed through
        the typeinfo word."""
        t = self.our_ti_off.get(cls)
        if cls not in self.S.vtables or t is None:
            return None
        return self.S.vtables[cls] + 8 - t

    # -- comparison --
    def ref_eq(self, ro, rs, vote=None):
        k1, k2 = ro[0], rs[0]
        if k1 == "fn":
            if k2 == "sfn":
                p = self.o2s.get(ro[1])
                if p is not None:
                    return "eq" if p == rs[1] else "ne"
                return "ne" if rs[1] in self.s2o else "?"
            if k2 == "scode":
                return "ne"
            return "ne"
        if k1 == "code":
            if k2 != "scode":
                return "ne"
            p = self.o2s.get(ro[1])
            if p is None:
                return "?"
            return "eq" if rs[1] - p == ro[2] else "ne"
        if k1 == "imp" and k2 == "sfn":
            if ro[1] in self.S.imports:
                return "ne"
            # a callee we do not build (prebuilt FreeType/Chipmunk,
            # compiler-rt): equal when every aligned call site of a paired
            # function names that shipped function the same
            names = self.named_imports.get(rs[1])
            if names and len(names) == 1 and ro[1] in names:
                return "eq"
            return "?"
        if k1 == "vt" and k2 in ("vt", "sdata"):
            b = self.vt_base(ro[1])
            if b is None:
                return "?"
            return "eq" if b + ro[2] == rs[-1] else "ne"
        if k1 == "imp" and k2 == "sdata" and ro[1] == "___dso_handle":
            return "eq" if rs[1] == self.S.mh_header else "ne"
        if k1 in ("data", "lit") and k2 == "sdata":
            if k1 == "lit":
                b = bytes.fromhex(ro[1])
                return "eq" if self.S.m.read(rs[1], len(b)) == b else "ne"
            did, off = ro[1], ro[2]
            if did in self.dpairs:
                return "eq" if self.dpairs[did] + off == rs[1] else "ne"
            data, size = self.O.data_info(did)
            if data is not None and size > off and any(data[off:]):
                want = data[off:].rstrip(b"\0")       # trailing alignment padding
                sb = self.S.m.read(rs[1], len(want))
                return "eq" if sb == want else "ne"
            if vote is not None:
                vote[did][rs[1] - off] += 1
            return "?"
        if k2 in ("sdata", "scode", "sfn"):
            return "?" if k1 in ("data", "imp") else "ne"
        if k1 == "data":
            return "?"
        return "eq" if ro == rs else "ne"

    def classify(self, fid, a, vote=None):
        f = self.O.funcs[fid]
        no = self.O.get_norm(f)
        ns = self.shipped_norm(a)
        n_o = len(f.insns)
        n_s = len(self.S.func_insns(a))
        st = collections.Counter()
        first = None
        if len(no) == len(ns) and all(x[0] == y[0] for x, y in zip(no, ns)):
            for i, (x, y) in enumerate(zip(no, ns)):
                if x[1] is None and y[1] is None:
                    continue
                if (x[1] is None) != (y[1] is None):
                    st["ne"] += 1
                    continue
                e = self.ref_eq(x[1], y[1], vote)
                st[e] += 1
                if e == "ne" and first is None:
                    first = i
            if n_o != n_s:
                cls = "length"
            elif st["ne"]:
                cls = "refs-differ"
            elif st["?"]:
                cls = "refs-unknown"
            else:
                cls = "identical"
        else:
            cls = "same-length" if n_o == n_s else "length"
            if vote is not None:
                # data votes from the instructions both sides have in common
                sm = difflib.SequenceMatcher(None, [x[0] for x in no], [y[0] for y in ns],
                                             autojunk=False)
                for i, j, k in sm.get_matching_blocks():
                    for x, y in zip(no[i:i + k], ns[j:j + k]):
                        if x[1] is not None and y[1] is not None:
                            self.ref_eq(x[1], y[1], vote)
            for i, (x, y) in enumerate(zip(no, ns)):
                if x[0] != y[0]:
                    first = i
                    break
        return {"class": cls, "n_ours": n_o, "n_shipped": n_s, "refs_ne": st["ne"],
                "refs_unknown": st["?"], "first_diff": first}

    def compare_all(self):
        # functions paired through a data table vote for the data they use
        # in turn (luaopen_* reached through loadedlibs use their luaL_Reg)
        while True:
            vote = collections.defaultdict(collections.Counter)
            for fid, a in self.o2s.items():
                self.classify(fid, a, vote)
            # data pairs: one candidate on both sides
            back = collections.defaultdict(set)
            for did, c in vote.items():
                for b in c:
                    back[b].add(did)
            for did, c in vote.items():
                if len(c) == 1:
                    b = next(iter(c))
                    if len(back[b]) == 1:
                        self.dpairs[did] = b
            n = self.anchor_data()
            if not n:
                break
            self.log(f"functions paired through paired data: {n}, +call {self.propagate()}")
        self.result = {fid: self.classify(fid, a) for fid, a in self.o2s.items()}

    def anchor_data(self):
        """Pair the functions a paired data symbol points to (property
        tables of member-function pointers, callback tables) with the
        functions the shipped table points to at the same offsets."""
        S, O = self.S, self.O
        n = 0
        for did, b in list(self.dpairs.items()):
            for off, ref in O.data_pointers(did).items():
                if ref[0] != "fn" or ref[1] in self.o2s:
                    continue
                a = S.m.u64(b + off)
                if a in S.ends and a not in self.s2o:
                    n += self.pair(ref[1], a, "data")
        return n

    # -- shipped origins --
    def origins(self):
        """{shipped addr: (origin, how)}: our unit for paired functions, else
        evidence (Objective-C class, RTTI class, source path string,
        neighbours)."""
        S, O = self.S, self.O
        org = {}
        for a, fid in self.s2o.items():
            org[a] = ("unit:" + O.funcs[fid].unit, "paired")
        for imp, (sign, cls, cat, sel) in S.imp_info.items():
            if imp not in org:
                org[imp] = (objc_origin(cls), "objc")
        our_classes = {}
        for cls, (oi, *_r) in getattr(self, "our_vtables", {}).items():
            our_classes[cls] = O.objs[oi]["unit"]
        for cls in S.vtables:
            _, vals = S.vt_slots(cls)
            for slot, (k, v) in enumerate(vals):
                if k != "sfn" or v in org:
                    continue
                how = f"vtable slot {slot}"
                if cls in our_classes:
                    org[v] = ("unit:" + our_classes[cls], how)
                elif cls.startswith(("NSt3__1", "St")):
                    org[v] = ("libc++", how)
                elif re.match(r"^N?\d*(google|firebase|absl|nanopb|protobuf)", cls):
                    org[v] = ("third-party:" + cls, how)
                else:
                    org[v] = ("class:" + cls, how)
        for a in S.starts:
            if a in org:
                continue
            for _, r in self.shipped_norm(a):
                if r is not None and r[0] == "str" and r[1] and r[1].endswith(SOURCE_EXT) and "/" in r[1]:
                    org[a] = (path_origin(r[1]), "path-string")
                    break
        for a, c in self.named_imports.items():
            if a not in org:
                nm = c.most_common(1)[0][0]
                lib = next((l for p, l in PREBUILT_C if nm.startswith(p)), None)
                org[a] = (("third-party:" + lib) if lib else ("missing:" + nm), "called-as")
        # neighbours: an unlabelled run between two functions of one origin
        prev = None
        run = []
        for a in S.starts:
            if a in org:
                if run and prev is not None and org[prev][0] == org[a][0]:
                    for b in run:
                        org[b] = (org[a][0], "neighbours")
                run = []
                prev = a
            else:
                run.append(a)
        return org


def path_origin(p):
    if JENKINS.match(p):
        return "src:" + JENKINS.sub("", p)
    m = re.search(r"/Pods/([^/]+)/", p)
    if m:
        return "third-party:" + m.group(1)
    for key, lib in (("Chipmunk", "Chipmunk2D (prebuilt)"), ("AppsFlyer", "AppsFlyer"),
                     ("Backtrace", "Backtrace"), ("PLCrash", "Backtrace")):
        if key in p:
            return "third-party:" + lib
    return "src:" + p


IOS_CLASS = re.compile(r"^N?\d*(CiOS|\w*iOS|\w*IOS|ImplementationMovie|HttpObject|CAXException)")


def origin_group(o):
    if o.startswith(("unit:Engine/porting/iOS", "src:Engine/porting/iOS")) or o == "app-objc" or \
            (o.startswith("class:") and IOS_CLASS.match(o[6:])):
        return "ios-port"
    if o.startswith("missing:"):
        return "called by ours, not defined by ours"
    if o.startswith(("unit:", "src:", "class:")):
        return "engine"
    if o.startswith("third-party:"):
        return o.split("/")[0] if o.count(":") == 1 else o
    if o == "libc++":
        return "libc++ (instantiations)"
    if o.startswith("objc:"):
        return "objc (other)"
    return "unknown"


# ---------------------------------------------------------------------------
# Names

def demangle_all(names):
    """Mach-O symbol -> demangled name (C++ names only; others unchanged)."""
    names = sorted(set(names))
    out = {n: n for n in names}
    cxx = [n for n in names if n.startswith("__Z")]
    if not cxx:
        return out
    try:
        r = subprocess.run([CXXFILT], input="\n".join(n[1:] for n in cxx),
                           capture_output=True, text=True)
        dm = r.stdout.splitlines()
    except OSError:
        return out
    if r.returncode == 0 and len(dm) == len(cxx):
        out.update(zip(cxx, dm))
    return out


CTOR_RE = re.compile(r"\d[A-Za-z_][A-Za-z0-9_]*?((?:C[12]|D[012]))E")


def display_names(O):
    raw = {}
    for fid, f in O.funcs.items():
        raw[fid] = f.name
    dm = demangle_all(sorted(set(raw.values())))
    out = {}
    for fid, n in raw.items():
        d = dm.get(n, n)
        # tell constructor/destructor variants apart (C1 complete, C2 base,
        # D0 deleting, D1 complete, D2 base)
        v = CTOR_RE.search(n)
        if v and ("::~" in d or "::" in d) and d != n:
            d = d.replace("(", f"[{v.group(1)}](", 1) if "(" in d else d + f" [{v.group(1)}]"
        out[fid] = d if ":" not in fid or fid.startswith("_") else f"{d} [{O.funcs[fid].unit}]"
    return out


# ---------------------------------------------------------------------------
# Reports

CLASSES = ["identical", "refs-unknown", "refs-differ", "same-length", "length"]
CLASS_HELP = {
    "identical": "same instructions; every reference resolves to the same target",
    "refs-unknown": "same instructions; some references cannot be checked (callee or data not paired)",
    "refs-differ": "same instructions; at least one reference goes elsewhere",
    "same-length": "same instruction count, some instructions differ (registers, operands, order)",
    "length": "different instruction count",
}


def unit_of_findings(rec):
    return rec.get("unit")


def write_reports(K, out, names):
    S, O = K.S, K.O
    out.mkdir(parents=True, exist_ok=True)
    org = K.origins()
    findings = []
    for fid, f in O.funcs.items():
        rec = {"kind": "ours", "fid": fid, "name": names[fid], "unit": f.unit,
               "size": len(f.insns), "weak": f.weak}
        if len(f.units) > 1:
            rec["also_in"] = f.units[1:]
        a = K.o2s.get(fid)
        if a is not None:
            rec.update({"shipped": f"{a:#x}", "how": K.how[fid],
                        "guess": K.how[fid] not in STRONG})
            rec.update(K.result[fid])
            yes, no = K.evidence(fid, a)
            rec["callers_agree"], rec["callers_disagree"] = yes, no
            rec["suspect"] = no > yes and rec["class"] not in ("identical", "refs-unknown")
        else:
            rec["shipped"] = None
            rec["class"] = "unpaired"
        findings.append(rec)
    callers = collections.Counter()
    paired_callers = collections.Counter()
    for fid, f in O.funcs.items():
        for _, r in O.get_norm(f):
            if r is not None and r[0] == "fn" and r[1] != fid:
                callers[r[1]] += 1
                if fid in K.o2s:
                    paired_callers[r[1]] += 1
    vt_funcs, vt_shipped = set(), set()
    for cls, (oi, sym, size, slots) in K.our_vtables.items():
        for r in slots.values():
            if r[0] == "fn":
                vt_funcs.add(r[1])
                if cls in S.vtables:
                    vt_shipped.add(r[1])
    for rec in findings:
        if rec["class"] == "unpaired":
            rec["referenced"] = callers[rec["fid"]] > 0 or rec["fid"] in vt_funcs
            # used by a paired function or by a vtable that shipped has:
            # shipped should have a twin unless it was inlined there.
            rec["expected"] = paired_callers[rec["fid"]] > 0 or rec["fid"] in vt_shipped
    sfind = []
    for a in S.starts:
        if a in K.s2o:
            continue
        o, how = org.get(a, ("unknown", ""))
        rec = {"kind": "shipped", "shipped": f"{a:#x}",
               "size": (S.ends[a] - a) // 4, "origin": o, "origin_how": how,
               "group": origin_group(o)}
        if a in S.imp_info:
            sign, cls, cat, sel = S.imp_info[a]
            rec["objc"] = f"{sign}[{cls}{'(' + cat + ')' if cat else ''} {sel}]"
        if a in K.named_imports:
            rec["called_as"] = K.named_imports[a].most_common(1)[0][0]
        sfind.append(rec)
    with open(out / "findings.jsonl", "w") as fh:
        for rec in findings + sfind:
            fh.write(json.dumps(rec) + "\n")

    # pairs.tsv
    with open(out / "pairs.tsv", "w") as fh:
        fh.write("shipped\tclass\thow\tn_ours\tn_shipped\tunit\tname\n")
        for rec in sorted((r for r in findings if r["shipped"]), key=lambda r: r["shipped"]):
            fh.write(f"{rec['shipped']}\t{rec['class']}\t{rec['how']}\t{rec['n_ours']}\t"
                     f"{rec['n_shipped']}\t{rec['unit']}\t{rec['name']}\n")

    # summary
    L = []
    L.append("# iOS arm64: our objects vs the shipped LoveLive executable\n")
    L.append(f"Shipped: `{S.path}`  ")
    L.append(f"Objects: `{O.objdir}` ({len(O.objs)} units)\n")
    paired = [r for r in findings if r["shipped"]]
    L.append("## Functions\n")
    L.append(f"- shipped functions (LC_FUNCTION_STARTS in __text): {len(S.starts)}")
    L.append(f"- our functions (one per name; weak duplicates counted once): {len(O.funcs)}")
    L.append(f"- paired: {len(paired)} ({sum(1 for r in paired if not r['guess'])} by anchors or "
             f"call-graph propagation, {sum(1 for r in paired if r['guess'])} guessed)")
    unp = [r for r in findings if not r["shipped"]]
    ne = sum(1 for r in unp if r["expected"])
    nr = sum(1 for r in unp if r["referenced"] and not r["expected"])
    L.append(f"- ours unpaired: {len(unp)}: {ne} used by a paired function or a vtable shipped has "
             f"(shipped should have a twin unless it inlined it), {nr} used only by unpaired code, "
             f"{len(unp) - ne - nr} unreferenced (dead-stripped, or not in shipped at all)")
    L.append(f"- shipped unpaired: {len(sfind)}")
    L.append(f"- suspect pairs (more paired callers disagree than agree; an inlining difference "
             f"or a mispair): {sum(1 for r in paired if r['suspect'])}; candidates rejected "
             f"for that reason while pairing: {len(K.rejected)}\n")
    L.append("### Pair classes\n")
    L.append("| class | all pairs | not guessed | guessed | meaning |")
    L.append("|---|---|---|---|---|")
    for c in CLASSES:
        a = sum(1 for r in paired if r["class"] == c)
        g = sum(1 for r in paired if r["class"] == c and r["guess"])
        L.append(f"| {c} | {a} | {a - g} | {g} | {CLASS_HELP[c]} |")
    L.append("")
    L.append("### Pairing methods\n")
    L.append("| method | pairs | identical | guess |")
    L.append("|---|---|---|---|")
    for m, n in collections.Counter(r["how"] for r in paired).most_common():
        ide = sum(1 for r in paired if r["how"] == m and r["class"] == "identical")
        L.append(f"| {m} | {n} | {ide} | {'yes' if m not in STRONG else 'no'} |")
    L.append("")
    L.append("### Shipped functions by estimated origin\n")
    L.append("Origin of an unpaired shipped function comes from, in order: Objective-C class, "
             "vtable class (RTTI), a source-path string it references, a call from a paired "
             "function to a symbol we do not define, else the origin shared by both neighbours "
             "in address order (ld64 lays out each object's functions contiguously).\n")
    groups = collections.Counter()
    gp = collections.Counter()
    for a in S.starts:
        o = org.get(a, ("unknown", ""))[0]
        g = origin_group(o)
        groups[g] += 1
        if a in K.s2o:
            gp[g] += 1
    L.append("| origin | shipped functions | paired | unpaired |")
    L.append("|---|---|---|---|")
    for g, n in groups.most_common():
        L.append(f"| {g} | {n} | {gp[g]} | {n - gp[g]} |")
    L.append("")
    # per unit
    L.append("## Per unit\n")
    L.append("| unit | ours | paired | " + " | ".join(CLASSES) + " | unpaired (of which expected) |")
    L.append("|---|---|---|" + "---|" * len(CLASSES) + "---|")
    byunit = collections.defaultdict(list)
    for r in findings:
        byunit[r["unit"]].append(r)
    tot = collections.Counter()
    for u in sorted(byunit):
        rs = byunit[u]
        c = collections.Counter(r["class"] for r in rs)
        ref = sum(1 for r in rs if r["class"] == "unpaired" and r["expected"])
        pa = sum(1 for r in rs if r["shipped"])
        L.append(f"| {u} | {len(rs)} | {pa} | " + " | ".join(str(c[k]) for k in CLASSES)
                 + f" | {c['unpaired']} ({ref}) |")
    L.append("")
    L.append("## Data\n")
    L.append(f"- data symbols paired by position in pairs (no content check possible): {len(K.dpairs)}")
    L.append(f"- pairing conflicts (candidates left unpaired): {len(K.conflicts)}")
    L.append("- C strings: see strings.md; vtable shapes: see vtables.md\n")
    L.append(LIMITS)
    (out / "summary.md").write_text("\n".join(L) + "\n")

    # strings
    oc = O.cstrings()
    users = K.str_users_o
    missing = [(u, st) for st, us in oc.items() if st not in S.cstring_set for u in sorted(us)]
    strong = []
    weak = collections.defaultdict(list)
    for u, st in missing:
        fs = sorted(users.get(("str", st), ()))
        pu = [names[f] for f in fs if f in K.o2s and O.funcs[f].unit == u]
        if pu:
            strong.append((u, st, pu))
        else:
            weak[u].append(st)
    SL = ["# C strings in our objects that the shipped __cstring lacks\n",
          f"Our __cstring strings: {len(oc)}; shipped __cstring: {len(S.cstring_set)}; "
          f"(unit, string) entries of ours missing from shipped: {len(missing)}.\n",
          "## Used by paired functions (strong signal: the shipped twin does not have it)\n"]
    for u, st, pu in sorted(strong):
        SL.append(f"- {u}: {json.dumps(st)} -- used by {', '.join(pu)}")
    SL.append("\n## Used only by unpaired code, or by no code\n")
    SL.append("Different source text, or code that shipped does not have / dead-stripped "
              "(ld64 drops unreferenced C strings with the code using them).\n")
    for u in sorted(weak):
        SL.append(f"### {u}\n")
        for st in sorted(weak[u]):
            SL.append(f"- {json.dumps(st)}")
        SL.append("")
    (out / "strings.md").write_text("\n".join(SL) + "\n")

    # vtables
    VL = ["# vtable shapes (primary slot count, ours vs shipped)\n",
          "Shipped vtables are found from RTTI (typeinfo name -> typeinfo -> vtable). "
          "'not in shipped': no vtable for that class in shipped; for an abstract base "
          "class this is normal when every constructor storing it was inlined (the "
          "vtable is then dead-stripped while its typeinfo stays).\n",
          "| class | unit | ours | shipped | |", "|---|---|---|---|---|"]
    for cls, u, no, ns, st in sorted(K.vt_report, key=lambda x: (x[4] == "same", x[0])):
        VL.append(f"| {cls} | {u} | {no} | {ns if ns is not None else '-'} | {st} |")
    ours_cls = set(K.our_vtables)
    VL.append("\n## Shipped vtables with no vtable in our objects\n")
    for cls in sorted(S.vtables):
        if cls not in ours_cls:
            VL.append(f"- {cls} ({S.vt_slots(cls)[0]} slots)")
    (out / "vtables.md").write_text("\n".join(VL) + "\n")

    state = {"version": STATE_VERSION, "shipped": S.path, "objects": str(O.objdir),
             "o2s": K.o2s, "how": K.how, "dpairs": dict(K.dpairs),
             "named_imports": K.named_imports}
    with open(out / "state.pickle", "wb") as fh:
        pickle.dump(state, fh)
    return findings, sfind


LIMITS = """## Limits

- The shipped binary is linked; ours are objects. The linker dead-strips
  unreferenced functions and data, coalesces weak (inline/template) copies
  into one and rewrites adrp pairs (LOH); unreferenced functions of ours
  that are unpaired may simply be dead in shipped.
- Inlining decisions differ when source differs: a function that exists in
  ours but was inlined everywhere in shipped (or the reverse) cannot pair,
  and anchors on a string used by an inlined helper may pair the helper
  with its caller. Such pairs usually land in 'length' with a large size
  ratio; treat them with suspicion.
- 'order' and 'shape' pairs are guesses: 'order' pairs the n unpaired
  functions between two paired functions of one unit when shipped has
  exactly n unpaired functions between their twins; 'shape' pairs a
  function whose normalised instructions occur exactly once on each side.
- 'refs-unknown' means the instructions match but at least one callee or
  data reference could not be checked (target unpaired, or data whose
  contents are pointers or zero). Data symbols are paired by position from
  otherwise matching pairs when that position is unambiguous.
- Third-party code is recognised only by Objective-C class prefix, RTTI
  name and neighbourhood; C functions of SDKs without either show as
  'unknown'.
"""


def load_state(out):
    p = out / "state.pickle"
    if not p.exists():
        sys.exit(f"no {p}: run `compare.py run` first")
    with open(p, "rb") as fh:
        st = pickle.load(fh)
    if st.get("version") != STATE_VERSION:
        sys.exit("state from an older compare.py: run `compare.py run` again")
    return st


def build(shipped, objects, log):
    log(f"shipped: {shipped}")
    S = Shipped(shipped)
    S.load_code()
    log(f"  {len(S.starts)} functions, {len(S.objc_methods)} ObjC methods, "
        f"{len(S.vtables)} vtables, {len(S.cstrings)} C strings")
    log(f"objects: {objects}")
    O = Ours(objects)
    O.cstring_align = S.cstring_align
    log(f"  {len(O.objs)} objects, {len(O.funcs)} functions")
    return S, O


def restore(S, O, st):
    K = Comparer(S, O, log=lambda *a: None)
    for fid, a in st["o2s"].items():
        if fid in O.funcs:
            K.pair(fid, a, st["how"][fid])
    K.dpairs = st["dpairs"]
    K.named_imports = st["named_imports"]
    return K


# ---------------------------------------------------------------------------
# show

def side_by_side(K, fid, a, names, width=60):
    S, O = K.S, K.O
    f = O.funcs[fid]
    no = O.get_norm(f)
    ns = K.shipped_norm(a)
    def namer_o(x):
        return names.get(x, x)
    def namer_s(x):
        if x in K.s2o:
            return names.get(K.s2o[x], K.s2o[x])
        return f"sub_{x:x}"
    def fmt(t, r, side):
        if r is None:
            return t
        if r[0] in ("fn",):
            s = namer_o(r[1])
        elif r[0] == "sfn":
            s = namer_s(r[1])
        elif r[0] == "sdata" and r[1] in rev_data:
            s = f"{rev_data[r[1]]} (paired data)"
        else:
            s = fmt_ref(r)
        return t.replace("@", "<" + s + ">", 1)
    rev_data = {b: d for d, b in K.dpairs.items()}
    res = K.classify(fid, a)
    nm = names[fid] if names[fid].endswith("]") else f"{names[fid]}  [{f.unit}]"
    L = [f"ours:    {nm}  {len(f.insns)} instructions",
         f"shipped: {a:#x}  {res['n_shipped']} instructions  (paired by {K.how.get(fid)})",
         f"class:   {res['class']}  (refs differing {res['refs_ne']}, unchecked {res['refs_unknown']})",
         "", "normalised (adrp and nop dropped; '!' marks a difference):", ""]
    to = [x[0] for x in no]
    ts = [x[0] for x in ns]
    sm = difflib.SequenceMatcher(None, to, ts, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        for k in range(max(i2 - i1, j2 - j1)):
            x = no[i1 + k] if i1 + k < i2 else None
            y = ns[j1 + k] if j1 + k < j2 else None
            l = fmt(*x, "o") if x else ""
            r = fmt(*y, "s") if y else ""
            mark = " "
            if op != "equal":
                mark = "!"
            elif x[1] is not None and y[1] is not None and K.ref_eq(x[1], y[1]) == "ne":
                mark = "!"
            elif x[1] is not None and y[1] is not None and K.ref_eq(x[1], y[1]) == "?":
                mark = "?"
            L.append(f"{l[:width]:<{width}} {mark} {r[:width]}")
    return "\n".join(L)


def find_fids(O, names, q):
    if q in O.funcs:
        return [q]
    if "_" + q in O.funcs:
        return ["_" + q]
    hits = [fid for fid in O.funcs if q == names[fid] or q == O.funcs[fid].name]
    if hits:
        return hits
    hits = [fid for fid in O.funcs if q in names[fid] or q in fid]
    exact = [fid for fid in hits if names[fid].split("(")[0].split("[")[0] == q and ") (." not in names[fid]]
    return exact if len(exact) == 1 else hits


# ---------------------------------------------------------------------------
# main

def default_objects():
    env = os.environ.get("SIF_IOS_OUT")
    base = Path(env) if env else HERE.parent.parent / "sif-ios-out"
    return base / "objects"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="\n".join(__doc__.splitlines()[2:7]))
    ap.add_argument("cmd", choices=["run", "show", "unit", "find"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--shipped", type=Path, default=DEFAULT_SHIPPED)
    ap.add_argument("--objects", type=Path, default=None,
                    help="directory of our .o files (default $SIF_IOS_OUT/objects or ./sif-ios-out/objects)")
    ap.add_argument("--out", type=Path, default=None,
                    help="report directory (default: <objects>/../compare)")
    ap.add_argument("--all", action="store_true", help="unit: list every function, not only non-identical")
    a = ap.parse_args()
    objects = (a.objects or default_objects()).expanduser().resolve()
    out = (a.out or objects.parent / "compare").expanduser().resolve()
    log = lambda *x: print("[compare]", *x, file=sys.stderr, flush=True)

    if a.cmd == "run":
        S, O = build(a.shipped, objects, log)
        K = Comparer(S, O, log)
        K.run_pairing()
        K.compare_all()
        names = display_names(O)
        findings, sfind = write_reports(K, out, names)
        log(f"reports in {out}")
        print((out / "summary.md").read_text().split("## Per unit")[0])
        return

    if a.cmd == "unit":
        if not a.arg:
            sys.exit("unit needs a path (or part of one)")
        recs = [json.loads(l) for l in open(out / "findings.jsonl")]
        mine = [r for r in recs if r["kind"] == "ours" and a.arg in r["unit"]]
        if not mine:
            # no object of ours (e.g. the unit does not compile yet): list the
            # shipped functions whose estimated origin names it
            stem = Path(a.arg).name.split(".")[0]
            ship = [r for r in recs if r["kind"] == "shipped" and stem and
                    (stem in r["origin"] or stem in r.get("objc", ""))]
            print(f"no object of ours matches {a.arg}; {len(ship)} unpaired shipped "
                  f"functions have an origin naming {stem!r}:")
            for r in ship:
                print(f"  {r['shipped']} {r['size']:>5}  {r['origin']} ({r['origin_how']})"
                      + (f"  {r['objc']}" if "objc" in r else ""))
            return
        for u in sorted(set(r["unit"] for r in mine)):
            rs = [r for r in mine if r["unit"] == u]
            c = collections.Counter(r["class"] for r in rs)
            print(f"{u}: {len(rs)} functions, " + ", ".join(f"{k} {c[k]}" for k in CLASSES + ["unpaired"] if c[k]))
            for r in sorted(rs, key=lambda r: (CLASSES + ["unpaired"]).index(r["class"])):
                if r["class"] == "identical" and not a.all:
                    continue
                if r["shipped"]:
                    g = " GUESS" if r["guess"] else ""
                    print(f"  {r['class']:<13} {r['shipped']} {r['n_ours']:>5}/{r['n_shipped']:<5} "
                          f"{r['how']}{g}  {r['name']}")
                else:
                    why = ("expected" if r["expected"] else
                           "referenced" if r["referenced"] else "unreferenced")
                    print(f"  {'unpaired':<13} {'':11} {r['size']:>5}       {why}  {r['name']}")
            print()
        return

    if a.cmd == "find":
        recs = [json.loads(l) for l in open(out / "findings.jsonl")]
        q = a.arg or ""
        for r in recs:
            text = " ".join(str(r.get(k, "")) for k in ("name", "fid", "shipped", "objc", "called_as", "origin"))
            if q in text:
                print(json.dumps(r))
        return

    if a.cmd == "show":
        st = load_state(out)
        S, O = build(Path(st["shipped"]), Path(st["objects"]), log)
        K = restore(S, O, st)
        names = display_names(O)
        q = a.arg or ""
        if q.startswith("0x"):
            addr = int(q, 16)
            if addr not in K.s2o:
                print(f"{addr:#x} is not paired; shipped listing:")
                for t, r in K.shipped_norm(addr):
                    print("  " + (t.replace("@", "<" + fmt_ref(r) + ">", 1) if r else t))
                return
            fids = [K.s2o[addr]]
        else:
            fids = find_fids(O, names, q)
        if not fids:
            sys.exit(f"no function matching {q}")
        if len(fids) > 1:
            print(f"{len(fids)} matches:")
            for f in fids[:50]:
                print(f"  {f}  {names[f]}")
            return
        fid = fids[0]
        if fid not in K.o2s:
            print(f"{names[fid]} [{O.funcs[fid].unit}] is not paired; our listing:")
            for t, r in O.get_norm(O.funcs[fid]):
                print("  " + (t.replace("@", "<" + fmt_ref(r) + ">", 1) if r else t))
            return
        print(side_by_side(K, fid, K.o2s[fid], names))
        return


if __name__ == "__main__":
    main()
