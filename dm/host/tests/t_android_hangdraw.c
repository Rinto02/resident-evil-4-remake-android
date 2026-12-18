// The stuck part's shaders ([re4-hangdraw-v2], dm/gfx/vk_android/vka_hangdraw.h): the ring keeps each recorded draw/dispatch with its
// segment and segment-local part, collect returns one part's entries oldest first, the compute predecessors before a segment are
// the most recent dispatches recorded before it, the aggregate covers every collected entry (indirect / mdi_max / bary_gs /
// direct vertices / distinct keys / top pairs), a wrapped ring leaves the old part out, and the hang record's counts
// accumulate across a submission's segment cuts.
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include "../../gfx/vk_android/vka_hangdraw.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    static vkhd_ring r;
    vkhd_ent out[8];
    char b[320];
    // segment 7 part 1: two draws; part 2: a draw and a dispatch; segment 8 part 1: another draw (part numbering is segment-local)
    vkhd_push(&r, 6, 0, 1, VKHD_DISPATCH, 1, 0, 0, 0, 0, 0, 0x77, 0, 1, 0, 0);   // a compute predecessor of segment 7
    vkhd_push(&r, 6, 0, 1, VKHD_DRAW, 0, 0x11, 0x22, 0, 0, 0, 0, 9, 1, 0, 0);          // not a predecessor (a draw)
    vkhd_push(&r, 7, 1, 1, VKHD_DRAW, 0, 0xaa, 0xbb, 0, 0, 0, 0, 100, 1, 0, 1);
    vkhd_push(&r, 7, 1, 1, VKHD_DRAW, 1, 0xaa, 0xcc, 0, 0, 0, 0, 0, 2, 512, 1);
    vkhd_push(&r, 7, 1, 2, VKHD_DRAW, 0, 0, 0xdd, 0, 0xee, 0xff, 0, 64, 1, 0, 0);
    vkhd_push(&r, 7, 1, 2, VKHD_DISPATCH, 0, 0, 0, 0, 0, 0, 0x99, 512, 1, 0, 0);
    vkhd_push(&r, 8, 2, 1, VKHD_DRAW, 0, 0xaa, 0xbb, 0, 0, 0, 0, 3, 1, 0, 0);
    CHECK(vkhd_collect(&r, 7, 1, out, 8) == 2 && out[0].fs == 0xbb && out[1].fs == 0xcc && out[1].ind,
          "segment 7 part 1 in order");
    CHECK(vkhd_collect(&r, 7, 2, out, 8) == 2 && out[0].mesh == 0xff && out[1].kind == VKHD_DISPATCH && out[1].cs == 0x99,
          "segment 7 part 2 holds the mesh draw and the dispatch");
    CHECK(vkhd_collect(&r, 8, 1, out, 8) == 1 && out[0].slot == 2, "segment 8 part 1 is its own part, not segment 7's");
    CHECK(vkhd_collect(&r, 7, 3, out, 8) == 0, "a part with nothing recorded collects nothing");
    // part 0: the whole segment, every part, oldest first (a lost device, whose part timestamps cannot be read)
    CHECK(vkhd_collect(&r, 7, 0, out, 8) == 4 && out[0].part == 1 && out[2].part == 2 && out[3].kind == VKHD_DISPATCH,
          "part 0 collects segment 7 whole, in order");
    CHECK(vkhd_collect(&r, 8, 0, out, 8) == 1 && out[0].slot == 2, "part 0 of segment 8 is its own draw");
    // distinct keys among a part's entries (the dump's summary), zero stages not counted
    vkhd_collect(&r, 7, 1, out, 8);
    CHECK(vkhd_distinct(out, 2, offsetof(vkhd_ent, vs)) == 1 && vkhd_distinct(out, 2, offsetof(vkhd_ent, fs)) == 2
          && vkhd_distinct(out, 2, offsetof(vkhd_ent, cs)) == 0, "distinct vs/fs/cs");
    vkhd_describe(&out[1], b, sizeof b);
    CHECK(strstr(b, "draw indirect") && strstr(b, "vs=00000000000000aa") && strstr(b, "fs=00000000000000cc")
          && strstr(b, "count=0 inst=2") && strstr(b, "mdi_max=512") && strstr(b, "bary_gs=1") && !strstr(b, "cs="), "%s", b);
    // compute predecessors: the dispatch before segment 7, not its draw, not segment 7's own dispatch; most recent max, oldest first
    CHECK(vkhd_collect_before(&r, 7, out, 8) == 1 && out[0].cs == 0x77 && out[0].ind, "segment 7's compute predecessor");
    CHECK(vkhd_collect_before(&r, 8, out, 1) == 2 && out[0].cs == 0x99, "segment 8's predecessors capped to the most recent, total counted");
    CHECK(vkhd_collect_before(&r, 6, out, 8) == 0, "the first segment has no predecessors");
    // the aggregate over every entry of segment 7: indirect/mdi/bary, direct vertices only, distinct keys, top pair
    { vkhd_ent all[8]; vkhd_agg a;
      uint32_t nf = vkhd_collect(&r, 7, 0, all, 8);
      vkhd_aggregate(all, nf, &a);
      CHECK(a.found == 4 && a.draws == 3 && a.dispatches == 1 && a.indirect == 1 && a.mdi == 1 && a.mdi_max == 512 && a.mdi_max_max == 512
            && a.bary == 2 && a.verts == 100 + 64 && a.groups == 512, "aggregate counts: found %u mdi %llu verts %llu", a.found,
            (unsigned long long)a.mdi_max, (unsigned long long)a.verts);
      CHECK(a.distinct[0] == 1 && a.distinct[1] == 3 && a.distinct[4] == 1 && a.distinct[5] == 1 && a.pairs == 4,
            "aggregate distinct/pairs: vs %u fs %u pairs %u", a.distinct[0], a.distinct[1], a.pairs);
      CHECK(a.top[0].n == 1, "aggregate top pair named");
      vkhd_aggregate(all, 2, &a);   // part 1 alone: the indirect draw's vertices are not its template count
      CHECK(a.verts == 100 && a.mdi_max == 512 && a.bary == 2, "part 1 aggregate: verts %llu", (unsigned long long)a.verts); }
    // an aggregate of more distinct pairs than a small table holds still terminates and counts them all
    { static vkhd_ent many[3000]; vkhd_agg a;
      for (uint32_t i = 0; i < 3000; i++) { memset(&many[i], 0, sizeof many[i]); many[i].vs = i + 1; many[i].fs = i + 100000; many[i].count = 3; many[i].inst = 1; }
      vkhd_aggregate(many, 3000, &a);
      CHECK(a.pairs == 3000 && a.distinct[0] == 3000 && a.distinct[1] == 3000 && a.verts == 9000 && a.top[0].n == 1,
            "aggregate of 3000 distinct pairs: pairs %u vs %u", a.pairs, a.distinct[0]); }
    // a cap below the match count still reports the whole match count
    CHECK(vkhd_collect(&r, 7, 1, out, 1) == 2 && out[0].fs == 0xbb, "capped collect counts all matches");
    // the ring wraps: after VKHD_N more pushes the old segment is gone, the new one collects whole
    for (uint32_t i = 0; i < VKHD_N; i++) vkhd_push(&r, 9, 0, 1, VKHD_DRAW, 0, i + 1, 0, 0, 0, 0, 0, 1, 1, 0, 0);
    CHECK(vkhd_collect(&r, 7, 1, out, 8) == 0, "a wrapped ring leaves the old part out");
    CHECK(vkhd_collect(&r, 9, 1, out, 8) == VKHD_N && out[0].vs == 1 && out[7].vs == 8, "the newest segment collects oldest first");
    // the hang record accumulates across cuts: two segments of one submission sum, a diff is against the segment's begin
    vkhd_sub begin = {10, 1, 2, 0, 3, 0, 0, 1, 4, 100, 5, 4, 1, 0};
    vkhd_sub now = {25, 3, 2, 1, 9, 2, 1, 1, 4, 160, 12, 9, 2, 1};
    vkhd_sub seg = vkhd_sub_diff(&now, &begin);
    CHECK(seg.real_draws == 15 && seg.ub == 6 && seg.pso_ns == 60 && seg.disp_attempts == 7 && seg.disp_elided == 1,
          "one segment's diff");
    vkhd_sub acc = seg;
    vkhd_sub_add(&acc, &seg);
    CHECK(acc.real_draws == 30 && acc.disp_direct == 10 && acc.bcopy == 0, "two segments accumulated, not overwritten");
    if (!fails) printf("t_android_hangdraw: ok\n");
    return fails != 0;
}
