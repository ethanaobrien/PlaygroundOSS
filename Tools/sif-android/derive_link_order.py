#!/usr/bin/env python3
"""Derive link-order.txt: the order of libGame's sources in the shipped .text.

Reads a sif-checker judgement of the shipped libGame.so against a build of
this tree (its recovered.tsv pairs the shipped functions with the rebuilt
ones) and the build's objects, and orders the build's sources by where
their functions are in the shipped file.

Each source is placed at the median shipped address of the functions only
its object defines (weak/COMDAT functions and names defined by several
objects say nothing about one object, and static initializers sit in
.text.startup). A source with no such function keeps its place after the
source before it in the build's current order. The result is written to
standard output, for review before it replaces link-order.txt.
"""

import argparse
import collections
import re
import statistics
import subprocess
from pathlib import Path


def defined_functions(path):
    out = subprocess.run(["nm", "--defined-only", str(path)],
                         capture_output=True, text=True, check=True).stdout
    names = []
    for line in out.splitlines():
        f = line.split()
        if len(f) == 3 and f[1] in "tT":
            names.append(f[2])
    return names


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--judgement", type=Path, required=True,
                    help="the --out directory of a sif-checker judge run")
    ap.add_argument("--build", type=Path, default=Path.home() / "work/sif-build")
    ap.add_argument("--abi", default="x86_64")
    a = ap.parse_args()

    mk = (a.build / "stage" / a.abi / "game/jni/sif-sources.mk").read_text()
    block = mk.split("SIF_SRC_FILES := \\\n", 1)[1].split("\n\n", 1)[0]
    srcs = [l.strip().rstrip("\\").strip() for l in block.splitlines() if l.strip()]

    objdir = a.build / a.abi / "objects"
    owners = collections.defaultdict(set)
    per_src = {}
    for s in srcs:
        obj = objdir / re.sub(r"\.(c|cpp|cc)$", ".o", s)
        names = [n for n in defined_functions(obj) if not n.startswith("_GLOBAL__sub_I")]
        per_src[s] = names
        for n in names:
            owners[n].add(s)

    rebuilt = collections.defaultdict(list)
    for line in subprocess.run(["nm", "--defined-only", str(a.build / a.abi / "unstripped/libGame.so")],
                               capture_output=True, text=True, check=True).stdout.splitlines():
        f = line.split()
        if len(f) == 3 and f[1] in "tT":
            rebuilt[f[2]].append(int(f[0], 16))

    to_orig = {}
    rows = (l.rstrip("\n").split("\t") for l in open(a.judgement / "recovered.tsv"))
    next(rows)
    for r in rows:
        if r[2] == "func" and r[4] != "-":
            to_orig[int(r[4], 16)] = int(r[0], 16)

    keys = {}
    for s in srcs:
        pos = []
        for n in per_src[s]:
            if len(owners[n]) != 1 or len(rebuilt.get(n, [])) != 1:
                continue
            o = to_orig.get(rebuilt[n][0])
            if o is not None:
                pos.append(o)
        if pos:
            keys[s] = statistics.median(pos)

    ordered, prev = [], None
    for i, s in enumerate(srcs):
        k = keys.get(s)
        if k is None:
            k = (prev if prev is not None else -1) + 1e-6
        ordered.append((k, i, s))
        prev = k
    ordered.sort()
    placed = sum(1 for s in srcs if s in keys)
    print("# libGame's sources in link order, as recovered from the shipped x86-64")
    print("# .text by Tools/sif-android/derive_link_order.py. One source per line.")
    print(f"# {placed} of {len(srcs)} placed by their own functions; the rest follow")
    print("# the source before them in the build's own order.")
    for _, _, s in ordered:
        print(s)


if __name__ == "__main__":
    main()
