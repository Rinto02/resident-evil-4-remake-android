// Which shaders the GPU was running when it hung (Android; the ring lives in vka_draw.c, checked by dm/host/tests/t_android_hangdraw.c).
// vka_hangparts.h names the part of a segment that started and did not finish and its segment-local draw range, but not the shaders in
// it. Every recorded draw and dispatch is pushed here with its segment (one vka_rp_sub_begin..commit run: a submission cut at a GPU wait
// continues as a new segment with its own part numbering), its part in that segment and its shader keys; at a hang the stuck part's
// entries are dumped as [re4-hangdraw-v2] lines, in fence order from the first fence not done (vka_exec.c), with the compute
// predecessors recorded before that submission (they write the indirect counts and storage its draws read) and an aggregate over
// every ring entry of each submission, not only the entries the dump lists. Pure functions and a lock-free ring: the replay
// thread pushes, the hang report (any thread)
// collects; an entry being overwritten as it is read fails its sequence check and is left out, never half-read.
#ifndef VKA_HANGDRAW_H
#define VKA_HANGDRAW_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>

enum { VKHD_N = 8192, VKHD_DRAW = 0, VKHD_DISPATCH = 1 };
typedef struct {
    _Atomic uint64_t seq;         // 0 while being written; else its place in the ring's order (1-based)
    uint64_t segment;             // the segment it was recorded in (vka_exec.c g_n_sub at its begin)
    uint32_t slot, part;          // the command-buffer slot, and the part in the segment (1-based, segment-local)
    uint64_t vs, fs, gs, task, mesh, cs;   // shader keys, 0 where the stage has none
    uint32_t count, inst;         // vertices/indices/workgroups (a dispatch: groups x*y*z, capped), instances; an indirect draw's
                                  // count is its record template, not what the GPU drew (mdi_max names that bound)
    uint32_t mdi_max;             // a GPU indirect-count multi-draw's maxDrawCount (vkCmdDraw*IndirectCount), 0 = not one
    uint8_t kind, ind, bary;      // VKHD_DRAW / VKHD_DISPATCH; indirect arguments; behind the synthetic barycentric geometry shader
} vkhd_ent;
typedef struct { _Atomic uint64_t next; vkhd_ent e[VKHD_N]; } vkhd_ring;

static inline void vkhd_push(vkhd_ring *r, uint64_t segment, uint32_t slot, uint32_t part, int kind, int ind,
                             uint64_t vs, uint64_t fs, uint64_t gs, uint64_t task, uint64_t mesh, uint64_t cs,
                             uint32_t count, uint32_t inst, uint32_t mdi_max, int bary) {
    uint64_t seq = atomic_fetch_add_explicit(&r->next, 1, memory_order_relaxed) + 1;
    vkhd_ent *e = &r->e[(seq - 1) % VKHD_N];
    atomic_store_explicit(&e->seq, 0, memory_order_relaxed);
    e->segment = segment; e->slot = slot; e->part = part;
    e->vs = vs; e->fs = fs; e->gs = gs; e->task = task; e->mesh = mesh; e->cs = cs;
    e->count = count; e->inst = inst; e->mdi_max = mdi_max;
    e->kind = (uint8_t)kind; e->ind = (uint8_t)(ind != 0); e->bary = (uint8_t)(bary != 0);
    atomic_store_explicit(&e->seq, seq, memory_order_release);
}

// The entries of one segment's part (part 0: every part of the segment, for a lost device, whose part timestamps cannot be read),
// oldest first, copied into out (at most max). Returns how many matched in the ring, which may be more than max, and less than the
// part held when the ring wrapped past it or draws were skipped before recording.
static inline uint32_t vkhd_collect(const vkhd_ring *r, uint64_t segment, uint32_t part, vkhd_ent *out, uint32_t max) {
    uint64_t hi = atomic_load_explicit(&r->next, memory_order_acquire);
    uint64_t lo = hi > VKHD_N ? hi - VKHD_N + 1 : 1;
    uint32_t found = 0;
    for (uint64_t seq = lo; seq <= hi; seq++) {
        const vkhd_ent *e = &r->e[(seq - 1) % VKHD_N];
        if (atomic_load_explicit(&e->seq, memory_order_acquire) != seq) continue;
        if (e->segment != segment || (part && e->part != part)) continue;
        if (found < max) {
            vkhd_ent copy;
            memcpy(&copy, e, sizeof copy);
            if (atomic_load_explicit(&e->seq, memory_order_acquire) != seq) continue;   // overwritten mid-copy: not evidence
            atomic_store_explicit(&copy.seq, seq, memory_order_relaxed);
            memcpy(&out[found], &copy, sizeof copy);
        }
        found++;
    }
    return found;
}


// The dispatches recorded before a segment's first ring entry (its compute predecessors: the work that wrote the indirect
// counts and storage the segment's draws read, in earlier segments that may already be done), the most recent max of them,
// oldest first. Returns how many such dispatches the ring holds, which may be more than max. A segment the ring has wrapped
// past has no first entry: every dispatch in the ring is then a predecessor, and the dump says so by its segment line.
static inline uint32_t vkhd_collect_before(const vkhd_ring *r, uint64_t segment, vkhd_ent *out, uint32_t max) {
    uint64_t hi = atomic_load_explicit(&r->next, memory_order_acquire);
    uint64_t lo = hi > VKHD_N ? hi - VKHD_N + 1 : 1, start = hi + 1;
    for (uint64_t seq = lo; seq <= hi; seq++) {
        const vkhd_ent *e = &r->e[(seq - 1) % VKHD_N];
        if (atomic_load_explicit(&e->seq, memory_order_acquire) == seq && e->segment == segment) { start = seq; break; }
    }
    uint32_t found = 0;
    for (uint64_t seq = lo; seq < start; seq++) {
        const vkhd_ent *e = &r->e[(seq - 1) % VKHD_N];
        if (atomic_load_explicit(&e->seq, memory_order_acquire) != seq || e->kind != VKHD_DISPATCH) continue;
        if (max) {
            vkhd_ent copy;
            memcpy(&copy, e, sizeof copy);
            if (atomic_load_explicit(&e->seq, memory_order_acquire) != seq) continue;
            atomic_store_explicit(&copy.seq, seq, memory_order_relaxed);
            if (found < max) memcpy(&out[found], &copy, sizeof copy);
            else { memmove(&out[0], &out[1], (max - 1) * sizeof *out); memcpy(&out[max - 1], &copy, sizeof copy); }
        }
        found++;
    }
    return found;
}

// An aggregate over every collected entry (the dump lists only the first ones): counts by kind, indirect and GPU
// indirect-count draws with their mdi_max bound, synthetic-barycentric draws, direct vertices (count x instances; an
// indirect draw's vertices are the GPU's and are not guessed) and direct dispatch groups, the distinct shader keys of each
// stage, and the most recorded shader pairs (a draw's vs/fs, a dispatch's cs) with their indirect / mdi_max / vertex totals
enum { VKHD_TOP = 8 };
typedef struct { uint64_t a, b; uint32_t n, ind, bary; uint64_t mdi_max, verts; } vkhd_pair;
typedef struct {
    uint32_t found, draws, dispatches, indirect, mdi, bary, distinct[6], pairs;
    uint64_t mdi_max, verts, groups;
    uint32_t mdi_max_max;
    vkhd_pair top[VKHD_TOP];
} vkhd_agg;
static inline uint64_t vkhd_hash(uint64_t x) { x ^= x >> 33; x *= 0xff51afd7ed558ccdull; x ^= x >> 33; return x; }
static inline void vkhd_aggregate(const vkhd_ent *e, uint32_t n, vkhd_agg *out) {
    enum { HN = 16384, PN = 16384 };   // past the ring's 8192 entries, so a probe always finds a free slot
    static uint64_t seen[6][HN];
    static vkhd_pair tab[PN];
    static uint8_t used[PN];
    memset(out, 0, sizeof *out); memset(seen, 0, sizeof seen); memset(tab, 0, sizeof tab); memset(used, 0, sizeof used);
    out->found = n;
    for (uint32_t i = 0; i < n; i++) {
        const vkhd_ent *x = &e[i];
        const uint64_t key[6] = {x->vs, x->fs, x->gs, x->task, x->mesh, x->cs};
        for (int st = 0; st < 6; st++) if (key[st]) {
            uint32_t h = (uint32_t)vkhd_hash(key[st]) & (HN - 1), probe = 0;
            while (seen[st][h] && seen[st][h] != key[st] && probe++ < HN) h = (h + 1) & (HN - 1);
            if (!seen[st][h]) { seen[st][h] = key[st]; out->distinct[st]++; }
        }
        uint64_t verts = 0;
        if (x->kind == VKHD_DISPATCH) { out->dispatches++; if (!x->ind) out->groups += x->count; }
        else {
            out->draws++;
            if (!x->ind) { verts = (uint64_t)x->count * x->inst; out->verts += verts; }
        }
        if (x->ind) out->indirect++;
        if (x->mdi_max) { out->mdi++; out->mdi_max += x->mdi_max; if (x->mdi_max > out->mdi_max_max) out->mdi_max_max = x->mdi_max; }
        if (x->bary) out->bary++;
        uint64_t a = x->kind == VKHD_DISPATCH ? x->cs : x->vs, b = x->kind == VKHD_DISPATCH ? 0 : x->fs;
        uint32_t h = (uint32_t)vkhd_hash(a ^ vkhd_hash(b + (uint64_t)x->kind)) & (PN - 1), probe = 0;
        while (used[h] && !(tab[h].a == a && tab[h].b == b) && probe++ < PN) h = (h + 1) & (PN - 1);
        if (used[h] && !(tab[h].a == a && tab[h].b == b)) continue;   // table full (past the ring's size): the counts above stand
        if (!used[h]) { used[h] = 1; tab[h].a = a; tab[h].b = b; out->pairs++; }
        tab[h].n++; tab[h].ind += x->ind != 0; tab[h].bary += x->bary != 0;
        tab[h].mdi_max += x->mdi_max; tab[h].verts += verts;
    }
    for (uint32_t h = 0; h < PN; h++) if (used[h]) {
        uint32_t j = 0;
        while (j < VKHD_TOP && out->top[j].n && out->top[j].n >= tab[h].n) j++;
        if (j == VKHD_TOP) continue;
        for (uint32_t k = VKHD_TOP - 1; k > j; k--) out->top[k] = out->top[k - 1];
        out->top[j] = tab[h];
    }
}

// Distinct nonzero keys of one stage field (offset of vs/fs/gs/task/mesh/cs in vkhd_ent) among n collected entries
static inline uint32_t vkhd_distinct(const vkhd_ent *e, uint32_t n, size_t off) {
    uint32_t d = 0;
    for (uint32_t i = 0; i < n; i++) {
        uint64_t k;
        memcpy(&k, (const char *)&e[i] + off, sizeof k);
        if (!k) continue;
        uint32_t j = 0;
        for (; j < i; j++) { uint64_t o; memcpy(&o, (const char *)&e[j] + off, sizeof o); if (o == k) break; }
        if (j == i) d++;
    }
    return d;
}

// One entry as a log line's tail: "draw vs=… fs=… count=… inst=…" (only the stages that have a shader are named)
static inline void vkhd_describe(const vkhd_ent *e, char *out, size_t n) {
    int w = snprintf(out, n, "%s%s", e->kind == VKHD_DISPATCH ? "dispatch" : "draw", e->ind ? " indirect" : "");
    const struct { const char *name; uint64_t key; } st[] = {
        {"vs", e->vs}, {"fs", e->fs}, {"gs", e->gs}, {"task", e->task}, {"mesh", e->mesh}, {"cs", e->cs}};
    for (unsigned i = 0; i < sizeof st / sizeof *st && w > 0 && (size_t)w < n; i++)
        if (st[i].key) w += snprintf(out + w, n - (size_t)w, " %s=%016llx", st[i].name, (unsigned long long)st[i].key);
    if (w > 0 && (size_t)w < n) w += snprintf(out + w, n - (size_t)w, " count=%u inst=%u", e->count, e->inst);
    if (e->mdi_max && w > 0 && (size_t)w < n) w += snprintf(out + w, n - (size_t)w, " mdi_max=%u", e->mdi_max);
    if (e->bary && w > 0 && (size_t)w < n) snprintf(out + w, n - (size_t)w, " bary_gs=1");
}

// One segment's work for the hang record (vka_exec.c g_hrec). A submission cut at a GPU wait commits once per segment under the same
// fence; the record accumulates across those cuts instead of keeping only the last segment's counts, and says how many segments it
// holds, so its totals are the submission's and its part/draw labels stay segment-local.
typedef struct {
    uint64_t real_draws, real_skipped, bcopy, bfill, ub, tcopy, reports, gbar, pushrec, pso_ns;
    uint64_t disp_attempts, disp_direct, disp_indirect, disp_elided;
} vkhd_sub;
static inline vkhd_sub vkhd_sub_diff(const vkhd_sub *now, const vkhd_sub *at_begin) {
#define VKHD_D(f) .f = now->f - at_begin->f
    vkhd_sub d = {VKHD_D(real_draws), VKHD_D(real_skipped), VKHD_D(bcopy), VKHD_D(bfill), VKHD_D(ub), VKHD_D(tcopy),
                  VKHD_D(reports), VKHD_D(gbar), VKHD_D(pushrec), VKHD_D(pso_ns), VKHD_D(disp_attempts),
                  VKHD_D(disp_direct), VKHD_D(disp_indirect), VKHD_D(disp_elided)};
#undef VKHD_D
    return d;
}
static inline void vkhd_sub_add(vkhd_sub *acc, const vkhd_sub *seg) {
#define VKHD_A(f) acc->f += seg->f
    VKHD_A(real_draws); VKHD_A(real_skipped); VKHD_A(bcopy); VKHD_A(bfill); VKHD_A(ub); VKHD_A(tcopy);
    VKHD_A(reports); VKHD_A(gbar); VKHD_A(pushrec); VKHD_A(pso_ns); VKHD_A(disp_attempts);
    VKHD_A(disp_direct); VKHD_A(disp_indirect); VKHD_A(disp_elided);
#undef VKHD_A
}
#endif
