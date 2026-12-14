# poly2tri source provenance

This tree is upstream poly2tri at commit
`6f70496b5d290f3b373765eea853afc1d1947eb4` (2012-04-07, "better
decision-making about when to Fill hole"; github.com/jhasse/poly2tri history),
with the implementation files named `*.cc.inl` and a few local edits listed
below.

Evidence (shipped iOS executable; Android compiles these files with NDEBUG, so
it bakes no poly2tri asserts but its code must stay byte-exact):

- Apple's `assert` reports `__FILE_NAME__`; the shipped asserts name
  `shapes.cc.inl`, `advancing_front.cc.inl`, `sweep.cc.inl` and `shapes.h`.
- Shipped assert lines: shapes.cc.inl 55 (MarkNeighbor), 153 (Legalize),
  166 (Index), 226 (PointCW), 240 (PointCCW); advancing_front.cc.inl 85
  (LocatePoint); sweep.cc.inl 125 and 142 (EdgeEvent, after a constructed but
  not thrown `std::runtime_error`), 770 (NextFlipPoint); shapes.h 141 (Edge).
  Of all upstream revisions only 6f70496 (until 544aec5, 2012-07-12) has the
  sweep.cc asserts at 125/142/770; its shapes.cc/shapes.h/advancing_front.cc
  lines match once the local edits below are counted.

Local edits (as shipped; names of the added Point fields are chosen):

- shapes.h: `Point` carries `unsigned int color; bool has_color;` after `x, y`
  (two lines: Edge's assert 139 -> 141). Shipped Point allocations are 0x30
  bytes with the vector at +0x18; CKLBUIPolygon stores a 32-bit colour at
  +0x10 and a flag at +0x14.
- shapes.cc.inl: `return 0;` after Index's `assert(0)` and `return NULL;`
  after PointCW's and PointCCW's (PointCW 225 -> 226, PointCCW 238 -> 240).
- sweep.cc.inl: `return ep;` after NextFlipPoint's `assert(0)`.
- sweep_context.cc.inl: the constructor zero-initialises front_, head_,
  tail_, af_head_, af_middle_, af_tail_, and MeshClean is the iterative
  version (both as upstream fixed them on 2013-05-01 in 91d1203/d5b79b0);
  required by the Android code.

The five implementation files are included by CKLBUIPolygon.cpp (Android's
source list takes only *.c/*.cpp), in the shipped .text order: shapes,
advancing_front, sweep_context, sweep, cdt.
