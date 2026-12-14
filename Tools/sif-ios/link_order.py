#!/usr/bin/env python3
"""Derive the order of our objects in the shipped executable's __text.

ld64 lays the objects of the -filelist out one after another, in list
order, each object's functions together. The comparer's pairs give, for
each of our functions, the address of its shipped twin; so the order of
our units by shipped address is the order in which the shipped app gave
its objects to the linker (Xcode's "Compile Sources" order).

    python3 Tools/sif-ios/link_order.py [--findings F] [--results R] [--write]

Reads <SIF_IOS_OUT>/compare/findings.jsonl (from `compare.py run`) and
<SIF_IOS_OUT>/results.json (for the build's unit list). Each unit is
placed by the median shipped address of its paired, non-guessed, non-weak
functions (guessed pairs only for a unit that has no other; outlined
`.cold`/OUTLINED_FUNCTION pieces left out: they sit apart from their unit). Units with no paired function (dead-stripped
in shipped, or no code) keep their place after the unit that precedes them
in the build's list. Prints how consistent the order is (units whose
address ranges interleave with a neighbour's); --write stores the order
in Tools/sif-ios/link-order.txt, which build.py uses for the link.
"""

import argparse
import collections
import json
import os
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER_FILE = HERE / "link-order.txt"


def derive(findings, results):
    units = [r["unit"] for r in json.loads(Path(results).read_text())["results"]]
    addrs = collections.defaultdict(list)
    guessed = collections.defaultdict(list)
    for line in open(findings):
        r = json.loads(line)
        if (r.get("kind") != "ours" or not r.get("shipped") or r.get("weak")
                or ".cold." in r["name"] or "OUTLINED_FUNCTION" in r["name"]
                or r["unit"] not in units):
            continue
        (guessed if r.get("guess") else addrs)[r["unit"]].append(int(r["shipped"], 16))
    # A unit with only guessed pairs (main.m: its main pairs by shape, and
    # is the LC_MAIN entry point) is placed by those.
    for u, v in guessed.items():
        if u not in addrs:
            addrs[u] = v
    key = {u: statistics.median(v) for u, v in addrs.items()}
    placed = sorted(key, key=key.get)
    # Units without pairs follow the unit before them in the build list.
    after = collections.defaultdict(list)
    prev = None
    for u in units:
        if u in key:
            prev = u
        else:
            after[prev].append(u)
    order = list(after[None])
    for u in placed:
        order.append(u)
        order += after[u]
    # Consistency: a unit's middle half of addresses should not reach into
    # the next placed unit's.
    spans = {}
    for u, v in addrs.items():
        v = sorted(v)
        spans[u] = (v[0], v[-1], v[len(v) // 4], v[(3 * len(v)) // 4])
    clashes = []
    for a, b in zip(placed, placed[1:]):
        if spans[a][1] > spans[b][0]:
            clashes.append((a, b, spans[a][3] > spans[b][2]))
    return order, placed, clashes, spans


def main():
    out = Path(os.environ.get("SIF_IOS_OUT", HERE.parent.parent / "sif-ios-out"))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--findings", default=out / "compare" / "findings.jsonl")
    ap.add_argument("--results", default=out / "results.json")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    order, placed, clashes, spans = derive(a.findings, a.results)
    print(f"{len(order)} units, {len(placed)} placed by shipped address, "
          f"{len(order) - len(placed)} without pairs placed after their build-list predecessor")
    print(f"{len(clashes)} neighbour pairs whose address ranges touch "
          f"({sum(1 for c in clashes if c[2])} whose middle halves interleave):")
    for x, y, core in clashes:
        print(f"  {'INTERLEAVED ' if core else ''}{x} [{spans[x][0]:#x}..{spans[x][1]:#x}] / "
              f"{y} [{spans[y][0]:#x}..{spans[y][1]:#x}]")
    if a.write:
        ORDER_FILE.write_text(
            "# Object order of the shipped LoveLive 9.11 arm64 link (ld64 -filelist order),\n"
            "# derived by Tools/sif-ios/link_order.py from the comparer's pairs.\n"
            + "".join(u + "\n" for u in order))
        print(f"wrote {ORDER_FILE}")


if __name__ == "__main__":
    main()
