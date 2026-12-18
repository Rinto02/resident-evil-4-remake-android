// Raw global memory's pool table (dmsh_abi.h DMSH_GMEM_MAP_*), the parts that need no device (vka_draw.c gmem_map, vka_mem.c vka_mem_sink; t_android_gmem):
// - the lookup hints: the translator's helper (GlobalToStorage.cs TryGenerateRawStorageOp) reads word 6 of entry (chunk & (entries - 1)) for the address's 2 MiB chunk
//   (DMSH_GMEM_HINT_SHIFT); a hint names the entry holding the whole chunk, tagged with the chunk (chunk << 13 | entry), 0 = none, so a missing or colliding one searches.
//   Entry 0's words 6 and 7 are the sink (vk_android_spv.py gmem_sink, the device address where an access in no pool goes), so the chunks that map to entry 0
//   (c = 8192, 16384, ...) get no hint: written there, a hint overwrote the sink's low word;
// - the sink's address: 8 KiB aligned, so its low word, read as a hint for those chunks, names entry 0 (its low 13 bits are 0), which the helper takes as no hint;
// - the spans: word 7 of entries 1.., the byte length of a range inside one 4 GiB window, else 0. A raw load reuses the entry it chose last when the address has
//   the start's high word and (low - start low) < span (GlobalToStorage.cs, PR #1833): two table reads and two compares instead of the 64-bit range check. The
//   helper never reuses entry 0, whose word 7 is the sink's high word, not a span. A library from before the span reads no word 7, and one after it on an older
//   host sees 0 there and looks up as before
#ifndef VKA_GMEM_H
#define VKA_GMEM_H
#include <stdint.h>
#include <string.h>
#include "../nvn/dmsh_abi.h"

#define VKA_GMEM_INDEX_BITS 13   // log2 DMSH_GMEM_MAP_ENTRIES (GlobalToStorage.GmemMapLog2)
#define VKA_GMEM_HINT_WORD 6
#define VKA_GMEM_SPAN_WORD 7
#define VKA_GMEM_SINK_ALIGN (1u << VKA_GMEM_INDEX_BITS)   // a sink address whose index bits are 0 is never a hint

_Static_assert(DMSH_GMEM_MAP_ENTRIES == 1 << VKA_GMEM_INDEX_BITS, "the hint's index bits are the table's");

// The entry whose word 6 holds chunk c's hint; 0 for the chunks whose entry is entry 0 (the sink's): they get none
static inline uint32_t vka_gmem_hint_entry(uint64_t c) { return (uint32_t)(c & (DMSH_GMEM_MAP_ENTRIES - 1)); }

// The hints of a table whose entries 1..k hold the pools [lo, hi) by address (entry i + 1 = pool i): every 2 MiB chunk a pool holds whole, whose tag fits (chunks below
// 2^19, the helper's addrHigh < 256), at its entry unless that is entry 0. A later pool's chunk at the same entry replaces an earlier one's (the tag tells them apart)
// Every other entry's hint word is 0 first: an unused entry is all ones (start ~0), whose word 6 would read as entry 8191 tagged with chunk 2^19 - 1
static inline void vka_gmem_hints(uint8_t *table, const uint64_t *lo, const uint64_t *hi, int k) {
    for (uint32_t e = 1; e < DMSH_GMEM_MAP_ENTRIES; e++) memset(table + (size_t)e * DMSH_GMEM_MAP_ENTRY + VKA_GMEM_HINT_WORD * 4, 0, 4);
    for (int i = 0; i < k && i + 1 < DMSH_GMEM_MAP_ENTRIES; i++) {
        uint64_t size = 1ull << DMSH_GMEM_HINT_SHIFT, first = (lo[i] + size - 1) >> DMSH_GMEM_HINT_SHIFT, last = hi[i] >> DMSH_GMEM_HINT_SHIFT;
        for (uint64_t c = first; c < last && c < (1ull << (32 - VKA_GMEM_INDEX_BITS)); c++) {
            uint32_t e = vka_gmem_hint_entry(c);
            if (!e) continue;   // entry 0: the sink
            uint32_t hint = (uint32_t)(c << VKA_GMEM_INDEX_BITS | (unsigned)(i + 1));
            memcpy(table + (size_t)e * DMSH_GMEM_MAP_ENTRY + VKA_GMEM_HINT_WORD * 4, &hint, sizeof hint);
        }
    }
}

// Word 7 of the entry holding [lo, hi): its length when the range lies in one 4 GiB window (the high words of its first and last byte equal), else 0
static inline uint32_t vka_gmem_span(uint64_t lo, uint64_t hi) {
    return hi > lo && hi - lo <= UINT32_MAX && (lo >> 32) == ((hi - 1) >> 32) ? (uint32_t)(hi - lo) : 0;
}

// The sink's address in a buffer at device address raw of at least 2 * VKA_GMEM_SINK_ALIGN bytes
static inline uint64_t vka_gmem_sink_at(uint64_t raw) { return (raw + VKA_GMEM_SINK_ALIGN - 1) & ~(uint64_t)(VKA_GMEM_SINK_ALIGN - 1); }

// [re4-gmem-v3] Which mapped virtual-pool runs raw global memory places (vka_mem.c vka_mem_chunks): with
// DM_VK_GMEM_PLACE_ALL_MB > 0 every storage class is eligible under that cumulative cap (buffer-class and compressible
// texture pages alike, so a raw load into either reads its backing instead of the sink); = 0 is the old rule, buffer-class
// (0x100) runs only under DM_VK_GMEM_PLACE_MB. *all says which rule chose the cap. Negative values read as 0
static inline uint64_t vka_gmem_place_cap(int64_t place_all_mb, int64_t place_mb, int *all) {
    if (place_all_mb > 0) { if (all) *all = 1; return (uint64_t)place_all_mb << 20; }
    if (all) *all = 0;
    return place_mb > 0 ? (uint64_t)place_mb << 20 : 0;
}
static inline int vka_gmem_place_eligible(int32_t cls, int all) { return all || cls == 0x100; }
// A run's sink bytes by kind, so the proof's buffer + texture + tail is the whole sink: an unplaced piece after a placed
// piece of the same run is its tail (the part past a segment boundary the old clip left unclassified); any other unplaced
// piece is its storage class's (0 buffer-class, 1 compressible/other, 2 tail)
static inline int vka_gmem_sink_class(int32_t cls, uint64_t off, int seen_placed) {
    return off && seen_placed ? 2 : cls == 0x100 ? 0 : 1;
}
// One mapped run [phys, phys + len) split at the placed segments' boundaries (the segments sorted and disjoint, each with
// a device address): consecutive pieces, each wholly inside one segment (placed, with its device address) or wholly in a
// gap (unplaced, with its sink class). The old table took only the piece at the run's start and clipped it at that
// segment's end, so a tail in a later segment still read the sink and a run starting in a gap lost its placed part too
typedef struct { uint64_t off, len, bda; int placed, sink_class; } vka_gmem_piece;
typedef struct {
    uint64_t phys, len, off; int32_t cls;
    const uint64_t *slo, *shi, *sbda; int ns, seg, seen_placed;
} vka_gmem_splitter;
static inline void vka_gmem_split_init(vka_gmem_splitter *s, uint64_t phys, uint64_t len, int32_t cls,
                                       const uint64_t *slo, const uint64_t *shi, const uint64_t *sbda, int ns) {
    int lo = 0, hi = ns;   // the first segment ending after phys (the ends ascend with the starts: disjoint and sorted)
    while (lo < hi) { int m = (lo + hi) / 2; if (shi[m] <= phys) lo = m + 1; else hi = m; }
    *s = (vka_gmem_splitter){phys, len, 0, cls, slo, shi, sbda, ns, lo, 0};
}
static inline int vka_gmem_split_next(vka_gmem_splitter *s, vka_gmem_piece *p) {
    if (s->off >= s->len) return 0;
    uint64_t at = s->phys + s->off, left = s->len - s->off;
    while (s->seg < s->ns && s->shi[s->seg] <= at) s->seg++;
    p->off = s->off; p->bda = 0;
    if (s->seg < s->ns && s->slo[s->seg] <= at) {
        uint64_t room = s->shi[s->seg] - at;
        p->len = room < left ? room : left; p->placed = 1; p->sink_class = -1;
        p->bda = s->sbda[s->seg] + (at - s->slo[s->seg]);
        s->seen_placed = 1;
    } else {
        uint64_t room = s->seg < s->ns && s->slo[s->seg] < at + left ? s->slo[s->seg] - at : left;
        p->len = room; p->placed = 0; p->sink_class = vka_gmem_sink_class(s->cls, s->off, s->seen_placed);
    }
    s->off += p->len;
    return 1;
}
// Bytes of [phys, phys + len) the placed segments already cover: what placing the run still has to add (the cap is
// charged that, not the whole run, so a mostly placed run's small tail is not refused for its placed part)
static inline uint64_t vka_gmem_coverage(uint64_t phys, uint64_t len, int32_t cls,
                                         const uint64_t *slo, const uint64_t *shi, const uint64_t *sbda, int ns) {
    vka_gmem_splitter s; vka_gmem_piece p; uint64_t covered = 0;
    vka_gmem_split_init(&s, phys, len, cls, slo, shi, sbda, ns);
    while (vka_gmem_split_next(&s, &p)) if (p.placed) covered += p.len;
    return covered;
}

// Two sorted, disjoint chunk lists merged into one sorted table (vka_mem.c vka_mem_chunks: the placed segments and the
// sparse virtual pools' mapped runs, whose delta is their physical pages' device address less the virtual start). The
// first list wins an overlap: a second-list chunk that overlaps one already taken is dropped whole, never clipped into
// a range whose delta would be wrong for part of it. At most max chunks are written (the lowest addresses; the table's
// search needs them sorted); *dropped counts overlap drops and *overflow the chunks past max, when given
static inline int vka_gmem_merge(const uint64_t *alo, const uint64_t *ahi, const uint64_t *abda, int na,
                                 const uint64_t *blo, const uint64_t *bhi, const uint64_t *bbda, int nb,
                                 uint64_t *lo, uint64_t *hi, uint64_t *bda, int max, int *dropped, int *overflow) {
    int i = 0, j = 0, n = 0, drop = 0, over = 0;
    uint64_t taken_hi = 0;
    while (i < na || j < nb) {
        int from_a = j >= nb || (i < na && alo[i] <= blo[j]);
        uint64_t l = from_a ? alo[i] : blo[j], h = from_a ? ahi[i] : bhi[j], d = from_a ? abda[i] : bbda[j];
        if (from_a) i++; else j++;
        if (h <= l) { drop++; continue; }
        if (!from_a && i < na && alo[i] < h) { drop++; continue; }   // overlaps a placed segment not yet taken: the placed segments win
        if (!from_a && l < taken_hi) { drop++; continue; }   // overlaps a chunk already taken
        if (from_a && l < taken_hi) { drop++; continue; }    // (the first list is disjoint by construction; kept honest)
        if (n >= max) { over++; continue; }
        lo[n] = l; hi[n] = h; bda[n] = d; n++;
        if (h > taken_hi) taken_hi = h;
    }
    if (dropped) *dropped = drop;
    if (overflow) *overflow = over;
    return n;
}
#endif
