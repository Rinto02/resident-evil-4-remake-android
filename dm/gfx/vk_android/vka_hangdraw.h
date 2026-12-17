// Which shaders the GPU was running when it hung (Android; the ring lives in vka_draw.c, checked by dm/host/tests/t_android_hangdraw.c).
// vka_hangparts.h names the part of a segment that started and did not finish and its segment-local draw range, but not the shaders in
// it. Every recorded draw and dispatch is pushed here with its segment (one vka_rp_sub_begin..commit run: a submission cut at a GPU wait
// continues as a new segment with its own part numbering), its part in that segment and its shader keys; at a hang the stuck part's
// entries are dumped as [re4-hangdraw-v1] lines. With DM_VK_CHUNK=65 and DM_VK_CHUNK_PASS=65 a part holds about 65 draws, so the dump
// names a short list a bisect can work from. Pure functions and a lock-free ring: the replay thread pushes, the hang report (any thread)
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
    uint32_t count, inst;         // vertices/indices/workgroups (a dispatch: groups x*y*z, capped), instances
    uint8_t kind, ind;            // VKHD_DRAW / VKHD_DISPATCH; indirect arguments
} vkhd_ent;
typedef struct { _Atomic uint64_t next; vkhd_ent e[VKHD_N]; } vkhd_ring;

static inline void vkhd_push(vkhd_ring *r, uint64_t segment, uint32_t slot, uint32_t part, int kind, int ind,
                             uint64_t vs, uint64_t fs, uint64_t gs, uint64_t task, uint64_t mesh, uint64_t cs,
                             uint32_t count, uint32_t inst) {
    uint64_t seq = atomic_fetch_add_explicit(&r->next, 1, memory_order_relaxed) + 1;
    vkhd_ent *e = &r->e[(seq - 1) % VKHD_N];
    atomic_store_explicit(&e->seq, 0, memory_order_relaxed);
    e->segment = segment; e->slot = slot; e->part = part;
    e->vs = vs; e->fs = fs; e->gs = gs; e->task = task; e->mesh = mesh; e->cs = cs;
    e->count = count; e->inst = inst; e->kind = (uint8_t)kind; e->ind = (uint8_t)(ind != 0);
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
    if (w > 0 && (size_t)w < n) snprintf(out + w, n - (size_t)w, " count=%u inst=%u", e->count, e->inst);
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
