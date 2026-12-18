// The binding walker (vka_bind.h): nvn_mtl.m encode_args' sources for each binding kind, written once for the Vulkan replay and its Mac test
#include "vka_bind.h"
#include "vka_batch2.h"
_Atomic uint64_t vka_batch2_counts[VKA_B2_N];   // [re4-batch2-v1] (vka_batch2.h)
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

_Static_assert(DMSH_C2_TEX + DMSH_C2_ROW * DMSH_C2_TEX_SLOTS == DMSH_C2_SEPTEX && DMSH_C2_SEPTEX + DMSH_C2_ROW * DMSH_C2_SEP_SLOTS == DMSH_C2_SAMP
               && DMSH_C2_SAMP + DMSH_C2_ROW * DMSH_C2_SEP_SLOTS <= DMSH_DRV_SIZE, "NVN driver handle tables");

uint64_t vka_tex_slot(const vka_bstate *s, int st, unsigned reg) {
    return reg >= 32 && reg - 32 < DMSH_C2_IMG_SLOTS && s->img[st][reg - 32] ? s->img[st][reg - 32] : reg < VKA_NTEX ? s->tex[st][reg] : 0;
}
uint64_t vka_c2_handle(const vka_bstate *s, int st, unsigned b) {
    if (b >= DMSH_C2_TEX && b < DMSH_C2_SEPTEX && !((b - DMSH_C2_TEX) % DMSH_C2_ROW)) return vka_tex_slot(s, st, (b - DMSH_C2_TEX) / DMSH_C2_ROW);
    if (b >= DMSH_C2_SEPTEX && b < DMSH_C2_SAMP && !((b - DMSH_C2_SEPTEX) % DMSH_C2_ROW)) return s->tex[st][DMSH_SEPTEX_SLOT0 + (b - DMSH_C2_SEPTEX) / DMSH_C2_ROW];
    if (b >= DMSH_C2_SAMP && b < DMSH_C2_SAMP + DMSH_C2_ROW * DMSH_C2_SEP_SLOTS && !((b - DMSH_C2_SAMP) % DMSH_C2_ROW)) return s->samp[st][(b - DMSH_C2_SAMP) / DMSH_C2_ROW];
    return 0;
}
static uint64_t ubo_word(const vka_bstate *s, int st, int reg, unsigned off, unsigned n, vka_read_fn rd, void *ctx) {
    uint64_t v = 0;
    if (reg < 0 || reg >= 16 || !s->ubo[st][reg].addr || !rd) return 0;
    if (s->ubo[st][reg].size && off + n > s->ubo[st][reg].size) return 0;
    if (!rd(ctx, s->ubo[st][reg].addr + off, &v, n)) return 0;
    return v;
}
int vka_texu_elem = 1;
// Element k's byte offset past an array's base: a uniform buffer's array of 64-bit NVN handles that the shader indexes (BindlessToArray: the host fills element k from base + 8k)
static unsigned ubo_elem(const dmsh_vk_bind *b, unsigned k) { return b->count > 1 && vka_texu_elem ? 8u * k : 0; }
// A handle of all ones names no texture and no sampler: texture ID 0xFFFFF and sampler ID 0xFFF lie past every pool a game makes, and an engine writes the whole word as
// its "none" for a slot the shader's branch does not sample (Kirby and the Forgotten Land - Nintendo Switch 2 Edition, its Star-Crossed World shaders DeferredShading,
// VolumetricColorGrading and MeteorAreaRatePreCalculate: the slot's neighbours hold ordinary handles). It binds nothing, as a handle of 0 does; before, it read as unbound
// behind a [RED] line for a texture ID no pool registers (vka_draw.c), which named a fault where there was none. The reads are the same: zeros
#define HANDLE_NONE 0xffffffffu
static int ubo_tex_id(const vka_bstate *s, uint32_t h) { int t = (int)(h & 0xfffff); return t && h != HANDLE_NONE ? t + s->tex_base : 0; }
// A handle's sampler of pool slot 0 (VKA_SID_POOL_ZERO): the driver fills slot 0 of every sampler pool itself (linear, no mipmaps, clamp to edge), so a handle that names a texture
// and sampler 0 samples with that, not with the empty slot's sampler (vka_samp_default, nearest). The Witcher 3 samples its glyph atlas that way; with the nearest sampler thin
// strokes of the text dropped out. A handle of 0 is no binding. After upstream nxnative (#3049)
static int ubo_samp_id(const vka_bstate *s, uint32_t h) { if (h == HANDLE_NONE) return 0; int x = (int)(h >> 20); return x ? x + s->samp_base : h ? VKA_SID_POOL_ZERO : 0; }
// The sampler half of a combined image sampler (skind, sreg, soff); element k of an array
static int samp_of(const vka_bstate *s, int st, const dmsh_vk_bind *b, unsigned k, vka_read_fn rd, void *ctx) {
    switch (b->skind) {
    // [re4-batch2-v1] Sampler stride only when paired (sreg == reg) or its own SAMP array (the own-array
    // conversion below sets sreg = reg); any other sampler half repeats element 0 until census proves stride.
    case DMSH_VK_KIND_SAMP_TEX: { unsigned e = b->sreg == b->reg ? k : 0; if (k && !e) vka_b2_inc(VKA_B2_SAMP_REPEAT);
        return b->sreg >= 0 && b->sreg + (int)e < VKA_NTEX ? ubo_samp_id(s, (uint32_t)s->tex[st][b->sreg + e]) : 0; }
    case DMSH_VK_KIND_SAMP: { unsigned e = b->sreg == b->reg ? k : 0; if (k && !e) vka_b2_inc(VKA_B2_SAMP_REPEAT);
        return b->sreg >= 0 && b->sreg + (int)e < 128 ? ubo_samp_id(s, (uint32_t)s->samp[st][b->sreg + e]) : 0; }
    case DMSH_VK_KIND_SAMP_ID: return b->sreg > 0 ? b->sreg : 0;   // a constant of the shader (nvn_mtl.m NVN_RB_SAMPI): taken as it is
    case DMSH_VK_KIND_SAMP_UBO: {
        unsigned e = b->sreg == b->reg ? k : 0; if (k && !e) vka_b2_inc(VKA_B2_SAMP_REPEAT);
        uint32_t word = (uint32_t)ubo_word(s, st, b->sreg, b->soff + ubo_elem(b, e), 4, rd, ctx);
        if (b->flags & DMSH_VK_BF_SAMP_RAW) {
            if (word == HANDLE_NONE) return 0;
            unsigned id = word & 0xfff;
            return id ? (int)id + s->samp_base : 0;
        }
        return ubo_samp_id(s, word);
    }
    case DMSH_VK_KIND_SAMP_C2A: {   // the handle at c2 byte off + 8 k, ORed with the separate sampler word at soff (nvn_mtl.m NVN_RB_SAMPA)
        uint64_t sw = b->soff != 0xFFFF ? vka_c2_handle(s, st, b->soff) : 0;
        return ubo_samp_id(s, (uint32_t)(vka_c2_handle(s, st, b->off + 8u * k) | sw)); }
    default: return 0;
    }
}
static int desc_slot_limit(uint8_t kind) {
    switch (kind) {
    case DMSH_VK_KIND_CBUF: case DMSH_VK_KIND_SBUF: case DMSH_VK_KIND_UBO_PTR: return 16;
    case DMSH_VK_KIND_IMG: return 32;
    case DMSH_VK_KIND_SAMP: return 128;
    default: return VKA_NTEX;
    }
}

// The [re4-push-v1] bind counters (push_blocks.h): a storage buffer address the game pushed, by kind. Any walking thread, counts only
static _Atomic uint64_t g_reg21_seen[2], g_reg21_nonzero[2], g_reg21_zero[2], g_reg21_oob[2], g_reg21_first[2][3];
void dm_push_reg21_stats_get(dm_push_reg21_stats *out) {
    for (int k = 0; k < 2; k++) {
        out->seen[k] = atomic_load_explicit(&g_reg21_seen[k], memory_order_relaxed);
        out->nonzero[k] = atomic_load_explicit(&g_reg21_nonzero[k], memory_order_relaxed);
        out->zero[k] = atomic_load_explicit(&g_reg21_zero[k], memory_order_relaxed);
        out->oob[k] = atomic_load_explicit(&g_reg21_oob[k], memory_order_relaxed);
        for (int c = 0; c < 3; c++) out->first[k][c] = atomic_load_explicit(&g_reg21_first[k][c], memory_order_relaxed);
    }
}
// The [re4-imgpush-v2] bind counters (push_blocks.h): an image handle the game pushed, by kind. Any walking thread, counts only
static _Atomic uint64_t g_imgpush_seen[2], g_imgpush_nonzero[2], g_imgpush_zero[2], g_imgpush_oob[2];
void dm_imgpush_stats_get(dm_imgpush_stats *out) {
    for (int k = 0; k < 2; k++) {
        out->seen[k] = atomic_load_explicit(&g_imgpush_seen[k], memory_order_relaxed);
        out->nonzero[k] = atomic_load_explicit(&g_imgpush_nonzero[k], memory_order_relaxed);
        out->zero[k] = atomic_load_explicit(&g_imgpush_zero[k], memory_order_relaxed);
        out->oob[k] = atomic_load_explicit(&g_imgpush_oob[k], memory_order_relaxed);
    }
}
// The [re4-pool-base-v1] counters (vka_bind.h): c2 fields based for a pool reader, and sampler fields no 12-bit field can hold based
static _Atomic uint64_t g_pool_tex_based, g_pool_samp_based, g_pool_tex_overflow, g_pool_samp_overflow;
void vka_pool_base_stats_get(vka_pool_base_stats *out) {
    out->tex_based = atomic_load_explicit(&g_pool_tex_based, memory_order_relaxed);
    out->samp_based = atomic_load_explicit(&g_pool_samp_based, memory_order_relaxed);
    out->tex_overflow = atomic_load_explicit(&g_pool_tex_overflow, memory_order_relaxed);
    out->samp_overflow = atomic_load_explicit(&g_pool_samp_overflow, memory_order_relaxed);
}
// The [re4-iface-v1] descriptor-repeat counters (vka_bind.h): elements past the first that repeat element 0
static _Atomic uint64_t g_desc_repeat_kind[32], g_desc_repeat_skind[32];
void vka_desc_repeat_stats_get(vka_desc_repeat_stats *out) {
    for (int i = 0; i < 32; i++) {
        out->kind[i] = atomic_load_explicit(&g_desc_repeat_kind[i], memory_order_relaxed);
        out->skind[i] = atomic_load_explicit(&g_desc_repeat_skind[i], memory_order_relaxed);
    }
}
static int desc_repeat_kind(uint8_t kind) {   // striding kinds: repeat only past the slot range
    switch (kind) {
    case DMSH_VK_KIND_TEX: case DMSH_VK_KIND_TBUF: case DMSH_VK_KIND_IMG:
    case DMSH_VK_KIND_SAMP: case DMSH_VK_KIND_SAMP_TEX: return 1;
    default: return 0;
    }
}
static int desc_always_repeat(uint8_t kind) {   // [re4-batch2-v1] unproven stride reverted: every element past 0 repeats it, counted
    switch (kind) {
    case DMSH_VK_KIND_CBUF: case DMSH_VK_KIND_SBUF: case DMSH_VK_KIND_UBO_PTR: case DMSH_VK_KIND_SBUF_UBO: return 1;
    default: return 0;
    }
}
static int refuse(char *why, size_t n, const char *fmt, ...) {
    if (why && n) { va_list ap; va_start(ap, fmt); vsnprintf(why, n, fmt, ap); va_end(ap); }
    return VKA_WALK_REFUSE;
}

int vka_walk(const vka_bstate *s, int st, const dmsh_vk_entry *e, const dmsh_vk_bind *bs,
             uint32_t ssbo_align, uint64_t dev_align, vka_read_fn rd, void *ctx,
             vka_res *out, int max, int *uses_pool, char *why, size_t whyn) {
    int n = 0;
    if (st < 0 || st >= VKA_NSTAGE) return refuse(why, whyn, "NVN stage %d", st);
    for (unsigned i = 0; i < e->bind_count; i++) {
        const dmsh_vk_bind *b = &bs[i];
        if (b->kind == DMSH_VK_KIND_UNKNOWN) return refuse(why, whyn, "binding %u has no placed kind", b->binding);
        if (b->set == DMSH_VK_SET_POOL || b->kind == DMSH_VK_KIND_TEX_POOL || b->kind == DMSH_VK_KIND_SAMP_POOL) { if (uses_pool) *uses_pool = 1; continue; }
        unsigned cnt = b->count ? b->count : 1;
        for (unsigned k = 0; k < cnt; k++) {
            if (n >= max) return refuse(why, whyn, "more than %d descriptors", max);
            vka_res r = {.desc = b->desc, .flags = b->flags, .dim = b->dim, .binding = b->binding, .elem = (uint16_t)k, .kind = b->kind, .reg = (int16_t)b->reg, .off = b->off};
            int reg = b->reg;
            int noslot = (b->flags & DMSH_VK_BF_NOSLOT) || reg < 0;   // [re4-literal-base-v1] an older library's SBUF_UBO reg -2 is no slot here: c[1] is literals, never a base
            if (k && b->kind < 32 && (desc_always_repeat(b->kind) || (desc_repeat_kind(b->kind) && reg >= 0 && reg + (int)k >= desc_slot_limit(b->kind)))) {
                atomic_fetch_add_explicit(&g_desc_repeat_kind[b->kind], 1, memory_order_relaxed); vka_b2_inc(VKA_B2_DESC_REPEAT); }
            if (k && b->skind && desc_repeat_kind(b->skind) && b->skind < 32 && b->kind != b->skind && b->sreg >= 0 && b->sreg + (int)k >= desc_slot_limit(b->skind))
                atomic_fetch_add_explicit(&g_desc_repeat_skind[b->skind], 1, memory_order_relaxed);
            switch (b->kind) {
            case DMSH_VK_KIND_CBUF:
                if (!noslot && reg < 16 && s->ubo[st][reg].addr) { r.what = VKA_R_BUF; r.addr = s->ubo[st][reg].addr; r.size = s->ubo[st][reg].size; }   // [re4-batch2-v1] repeat element 0 (stride unproven)
                break;
            case DMSH_VK_KIND_C1: r.what = VKA_R_C1; break;
            case DMSH_VK_KIND_SUPPORT: r.what = VKA_R_SUPPORT; break;
            case DMSH_VK_KIND_DRVCB: r.what = VKA_R_DRV; r.bank = (int16_t)reg; break;
            case DMSH_VK_KIND_SBUF: case DMSH_VK_KIND_UBO_PTR: {
                const vka_range *u = noslot || reg >= 16 ? NULL : b->kind == DMSH_VK_KIND_SBUF ? &s->ssbo[st][reg] : &s->ubo[st][reg];   // [re4-batch2-v1] repeat element 0
                if (u && u->addr) { r.what = VKA_R_BUF; r.addr = u->addr; r.size = u->size; }
                break; }
            case DMSH_VK_KIND_SBUF_UBO: {
                uint64_t a = 0;
                if (!noslot && reg == DM_PUSH_SBUF_UBO_REG) {
                    // The address was pushed (c[24], push_blocks.h): the record's offset is the whole c[24] space's, its block included, and the word there
                    // is a plain 8-byte address. Bounded by the kind's logical size, so a compute record never reads a graphics-only block; outside it
                    // binds nothing and is counted, never a read past the state
                    int cs = st == 5;
                    uint32_t off = (uint32_t)b->off;   // [re4-batch2-v1] repeat element 0's address word
                    atomic_fetch_add_explicit(&g_reg21_seen[cs], 1, memory_order_relaxed);
                    if (off + 8 > dm_push_logical_size(cs)) atomic_fetch_add_explicit(&g_reg21_oob[cs], 1, memory_order_relaxed);
                    else {
                        memcpy(&a, s->push[cs] + off, 8);
                        uint64_t nz = atomic_fetch_add_explicit(a ? &g_reg21_nonzero[cs] : &g_reg21_zero[cs], 1, memory_order_relaxed);
                        if (a && rd && !(nz & 63)) {   // one in 64: the first word's class at the bound address (push_blocks.h), never its value
                            uint32_t w = 0;
                            int cls = !rd(ctx, a, &w, 4) ? 0 : w ? 2 : 1;
                            atomic_fetch_add_explicit(&g_reg21_first[cs][cls], 1, memory_order_relaxed);
                        }
                    }
                } else if (!noslot) a = ubo_word(s, st, reg, b->off, 8, rd, ctx);   // [re4-batch2-v1] repeat element 0
                if (a) { r.what = VKA_R_BUF; r.addr = a; r.size = 0; }   // the size is not known: to the end of the chunk (the storage alignment below is the ordinary one)
                break; }
            case DMSH_VK_KIND_TEX: case DMSH_VK_KIND_TEX_UBO: case DMSH_VK_KIND_TEX_C2A: {
                int tid = b->kind == DMSH_VK_KIND_TEX_UBO ? (noslot ? 0 : ubo_tex_id(s, (uint32_t)ubo_word(s, st, reg, b->off + ubo_elem(b, k), 4, rd, ctx)))
                        : b->kind == DMSH_VK_KIND_TEX_C2A ? ubo_tex_id(s, (uint32_t)vka_c2_handle(s, st, b->off + 8u * k))
                        : noslot || reg + (int)k >= VKA_NTEX ? 0 : ubo_tex_id(s, (uint32_t)vka_tex_slot(s, st, (unsigned)(reg + k)));   // [re4-iface-v1] element k: texture slot reg + k, its sampler half sreg + k
                int sid = b->skind ? samp_of(s, st, b, k, rd, ctx) : 0;
                // Two uniform words ORed into one handle (TEX_UBO with SAMP_UBO): the shader does not say which word carries the texture ID and which the sampler ID, and
                // the translator names the first operand the texture. A game that keeps its sampler words first (The Duskbloods Network Test's final blend: sampler IDs in
                // one block, texture IDs in another) had the IDs taken from the wrong words: texture 0, nothing bound and a black picture. Both IDs come from the OR
                if (b->kind == DMSH_VK_KIND_TEX_UBO && b->skind == DMSH_VK_KIND_SAMP_UBO && !(b->flags & DMSH_VK_BF_SAMP_RAW) && !noslot) {
                    unsigned se = b->sreg == b->reg ? k : 0;   // [re4-batch2-v1] sampler word repeats unless paired
                    uint32_t h = (uint32_t)ubo_word(s, st, reg, b->off + ubo_elem(b, k), 4, rd, ctx) | (uint32_t)ubo_word(s, st, b->sreg, b->soff + ubo_elem(b, se), 4, rd, ctx);
                    tid = ubo_tex_id(s, h); sid = ubo_samp_id(s, h);
                }
                if (tid) { r.what = VKA_R_TEX; r.tid = tid; r.sid = sid; }
                break; }
            case DMSH_VK_KIND_TBUF: {
                int tid = noslot || reg + (int)k >= VKA_NTEX ? 0 : ubo_tex_id(s, (uint32_t)vka_tex_slot(s, st, (unsigned)(reg + k)));   // [re4-iface-v1] element k: slot reg + k
                if (tid) { r.what = VKA_R_TBUF; r.tid = tid; }
                break; }
            case DMSH_VK_KIND_IMG: {
                int tid = noslot || reg + (int)k >= 32 ? 0 : ubo_tex_id(s, (uint32_t)s->img[st][reg + k]);   // [re4-iface-v1] element k: image slot reg + k
                if (tid) { r.what = VKA_R_IMG; r.tid = tid; }
                break; }
            case DMSH_VK_KIND_TBUF_UBO: {   // a buffer texture's handle in the game's uniform buffer, read as a texel buffer (vk_android_spv.py row_fetch_buffers; vka_tbuf.c)
                int tid = noslot ? 0 : ubo_tex_id(s, (uint32_t)ubo_word(s, st, reg, b->off + ubo_elem(b, k), 4, rd, ctx));
                if (tid) { r.what = VKA_R_TBUF; r.tid = tid; }
                break; }
            case DMSH_VK_KIND_IMG_UBO: {   // the image handle the game keeps in its uniform buffer (Unreal Engine 5 on the Switch 2: c[3]), read at bind time as tex_ubo's
                int one = b->flags & VKA_IMAGE_UNIFORM_INDEX;
                uint32_t handle = 0;
                if (!noslot && reg == DM_PUSH_SBUF_UBO_REG) {
                    // [re4-imgpush-v2] The handle was pushed (c[24], push_blocks.h): the record's offset is the whole c[24] space's, its block included,
                    // and the word there is the handle itself. Bounded by the kind's logical size, so a compute record never reads a graphics-only
                    // block; outside it binds nothing and is counted, never a read past the state. Downstream (the texture ID, the pool base, the
                    // uniform-index mirror) is the ordinary IMG_UBO path below, unchanged
                    int cs = st == 5;
                    uint32_t off = (uint32_t)b->off + (one ? 0 : ubo_elem(b, k));
                    atomic_fetch_add_explicit(&g_imgpush_seen[cs], 1, memory_order_relaxed);
                    if (off + 4 > dm_push_logical_size(cs)) atomic_fetch_add_explicit(&g_imgpush_oob[cs], 1, memory_order_relaxed);
                    else {
                        memcpy(&handle, s->push[cs] + off, 4);
                        atomic_fetch_add_explicit(handle ? &g_imgpush_nonzero[cs] : &g_imgpush_zero[cs], 1, memory_order_relaxed);
                    }
                } else if (!noslot) handle = (uint32_t)ubo_word(s, st, reg, b->off + (one ? 0 : ubo_elem(b, k)), 4, rd, ctx);
                unsigned index = handle & 0xfffff;
                if (index >= cnt) index = cnt - 1;
                int tid = one && k != index ? 0 : ubo_tex_id(s, handle);
                if (tid) { r.what = VKA_R_IMG; r.tid = tid; }
                break; }
            case DMSH_VK_KIND_SAMP: case DMSH_VK_KIND_SAMP_TEX: case DMSH_VK_KIND_SAMP_ID: case DMSH_VK_KIND_SAMP_UBO: case DMSH_VK_KIND_SAMP_C2A: {
                dmsh_vk_bind sb = *b; sb.skind = b->kind; sb.sreg = b->reg; sb.soff = b->kind == DMSH_VK_KIND_SAMP_C2A ? b->soff : b->off;   // a sampler on its own: its own fields name it
                int sid = noslot && b->kind != DMSH_VK_KIND_SAMP_C2A ? 0 : samp_of(s, st, &sb, k, rd, ctx);
                if (sid) { r.what = VKA_R_TEX; r.sid = sid; }
                break; }
            case DMSH_VK_KIND_GMEM_MAP: r.what = VKA_R_GMEM_MAP; break;
            case DMSH_VK_KIND_GMEM_LOG: r.what = VKA_R_GMEM_LOG; break;
            case DMSH_VK_KIND_SHARED_SPILL:
                if (!b->bytes || b->bytes % 4) return refuse(why, whyn, "binding %u: shared memory spill of %u bytes a slice", b->binding, b->bytes);
                r.what = VKA_R_SHARED_SPILL; r.size = b->bytes; break;
            default: return refuse(why, whyn, "binding %u: kind %u", b->binding, b->kind);
            }
            if (r.what == VKA_R_BUF && r.desc == 7 /* VK_DESCRIPTOR_TYPE_STORAGE_BUFFER */) {
                if (ssbo_align) { uint64_t d = r.addr & (ssbo_align - 1); r.addr -= d; if (r.size) r.size += d; }   // the shader adds the difference back
                else if (dev_align && (r.addr & (dev_align - 1)))
                    return refuse(why, whyn, "storage buffer (binding %u, slot %d) at %#llx is not %llu-byte aligned (a library built before ssbo_align)", b->binding, reg, (unsigned long long)r.addr, (unsigned long long)dev_align);
            }
            out[n++] = r;
        }
    }
    return n;
}

static int c0_ssbo_base(int st) { return st == 0 ? DMSH_C0_SSBO_VS : st == 1 ? DMSH_C0_SSBO_PS : st == 2 ? DMSH_C0_SSBO_GS : st == 5 ? DMSH_C0_SSBO_CS : st == 6 ? DMSH_C0_SSBO_TS : st == 7 ? DMSH_C0_SSBO_MS : -1; }

// The pixel stage's sample table (nvn_mtl.m c0_sample_rows): one byte per sample, x in the low nibble and y in the high one in 1/16 pixel, at Vulkan's standard sample locations
static void c0_sample_rows(uint8_t *d, uint32_t samples) {
    static const uint8_t pos[5][16] = {
        {0x88},
        {0xCC, 0x44},
        {0x26, 0x6E, 0xA2, 0xEA},
        {0x59, 0xB7, 0x9D, 0x35, 0xD3, 0x71, 0xFB, 0x1F},
        {0x99, 0x57, 0xA5, 0x7C, 0x63, 0xDA, 0xBD, 0x3B, 0xE6, 0x18, 0x24, 0xC2, 0x80, 0x4F, 0xFE, 0x01},
    };
    if (samples < 1 || samples > 16 || (samples & (samples - 1))) samples = 1;
    int l = __builtin_ctz(samples);
    uint32_t info[4] = {samples - 1, (uint32_t)l, 0, 0};
    memcpy(d + DMSH_C0_SAMPLE_TABLE, pos[l], DMSH_C0_SAMPLE_BYTES); memcpy(d + DMSH_C0_SAMPLE_INFO, info, sizeof info);
}

// One c2 handle word with the bound pools' bases in its fields ([re4-pool-base-v1] at vka_drv_fill): tex / samp say which fields the word holds
static uint32_t c2_based(const vka_bstate *s, uint32_t h, int tex, int samp) {
    if (!h || h == HANDLE_NONE) return h;
    uint32_t t = h & 0xfffff, x = h >> 20;
    if (tex && t && s->tex_base) {
        // [re4-pool-base-v2] The texture field is 20 bits and 0xFFFFF is the reserved all-ones "none" ID (nvn_dpool.h): a
        // based ID at or past it cannot be formed in the word. It becomes 0xFFFFF and is counted, never wrapped into
        // another pool's texture (the mask below wrapped it silently, as the sampler field did before its own guard)
        if (s->tex_base < 0 || t + (uint32_t)s->tex_base >= 0xfffff) { t = 0xfffff; atomic_fetch_add_explicit(&g_pool_tex_overflow, 1, memory_order_relaxed); }
        else { t += (uint32_t)s->tex_base; atomic_fetch_add_explicit(&g_pool_tex_based, 1, memory_order_relaxed); }
    }
    if (samp && x && s->samp_base) {
        if (x + (uint32_t)s->samp_base <= 0xfff) { x += (uint32_t)s->samp_base; atomic_fetch_add_explicit(&g_pool_samp_based, 1, memory_order_relaxed); }
        else atomic_fetch_add_explicit(&g_pool_samp_overflow, 1, memory_order_relaxed);   // unformable in 12 bits: pool-local stands, counted
    }
    return (t & 0xfffff) | x << 20;
}

size_t vka_drv_size(int bank) { return bank == DMSH_PUSH_BANK ? DM_PUSH_SIZE_GFX : DMSH_DRV_SIZE; }   // no stage here: a compute push segment is the graphics size with zeros past DM_PUSH_SIZE_CS
void vka_drv_fill(const vka_bstate *s, int st, int bank, int pool, uint8_t *d) {
    if (bank == DMSH_PUSH_BANK) { memcpy(d, s->push[st == 5], DM_PUSH_SIZE_GFX); return; }
    memset(d, 0, DMSH_DRV_SIZE);
    if (bank == 0) {
        int base = c0_ssbo_base(st);
        if (base >= 0) for (int r = 0; r < DMSH_C0_SSBO_SLOTS; r++) {
            uint64_t a = s->ssbo[st][r].addr; uint32_t n = (uint32_t)s->ssbo[st][r].size;
            memcpy(d + base + DMSH_C0_ROW * r, &a, 8); memcpy(d + base + DMSH_C0_ROW * r + 8, &n, 4);
        }
        if (st != 5) { const float max_point = 2047.0f; memcpy(d + DMSH_C0_POINT_SIZE, &max_point, 4); memcpy(d + DMSH_C0_BASE_INSTANCE, &s->base_instance, 4); }
        if (st == 1) c0_sample_rows(d, s->samples);
        if (st == 5) {
            memcpy(d + DMSH_C0_DISPATCH, s->dispatch, 12);
            // NVN2's compute driver segment keeps the counts at c0 + 4 too (x, y, z), below the per-shader layout the translator remaps from 0x10 (InstEmitAmpere.AMapC0):
            // a shader that indexes by them reads 0 otherwise and every workgroup of a column writes the same entry (upstream nxnative 0a759de7: nvn_mtl.m encode_args_; Fire Emblem Fortune's Weave's light culling)
            if (s->nvn2) memcpy(d + DMSH_C0_DISPATCH_NVN2, s->dispatch, 12);
            for (int r = 0; r < DMSH_C0_CS_UBO_SLOTS; r++) {
                uint64_t a = s->ubo[5][r].addr; uint32_t n = (uint32_t)s->ubo[5][r].size;
                memcpy(d + DMSH_C0_CS_UBO + DMSH_C0_ROW * r, &a, 8); memcpy(d + DMSH_C0_CS_UBO + DMSH_C0_ROW * r + 8, &n, 4);
            }
        }
    } else if (bank == 2) {
        // [re4-pool-base-v1] A shader that reads the pools (set 1) indexes the host's one table per kind with the ID it extracts from a handle, so
        // its c2 fields carry the bound pools' bases, as the host walk's own IDs do (ubo_tex_id / ubo_samp_id): pool-local, they named the first
        // pool's registrations whenever the bound pool was a later one. A shader that reads no pool gets the game's own handles. The texture
        // field is 20 bits and the pool ranges keep base + ID inside it (nvn_dpool.h reserves the all-ones ID past base 0); the sampler field is
        // 12 bits while the host table holds 16K samplers (vka_tex.c bindless_init) and the shader's pool array 4K (DMSH_VK_POOL_SAMP_COUNT), so
        // a based sampler ID past 0xFFF cannot be formed in the word at all: it keeps its pool-local ID, counted, never wrapped. A zero field and
        // the all-ones "none" handle stay as they are (a based zero would name another pool's slot 0). Handles the shader reads from a uniform
        // buffer or game memory are the game's own words and cannot be based here; the scene line counts pool draws under a nonzero base, which
        // is where those still read pool-local
        const uint64_t *tx = s->tex[st], *im = s->img[st];
        for (int r = 0; r < DMSH_C2_IMG_SLOTS; r++) { uint32_t ih = (uint32_t)im[r]; if (pool) ih = c2_based(s, ih, 1, 0); memcpy(d + DMSH_C2_IMG + DMSH_C2_ROW * r, &ih, 4); }
        for (int r = 0; r < DMSH_C2_TEX_SLOTS; r++) {   // a combined slot past 31 is written when it is bound and the image slot it shares is not
            if (r >= 32 && (!tx[r] || (r - 32 < DMSH_C2_IMG_SLOTS && im[r - 32]))) continue;
            uint32_t v = (uint32_t)tx[r]; if (pool) v = c2_based(s, v, 1, 1); memcpy(d + DMSH_C2_TEX + DMSH_C2_ROW * r, &v, 4);
        }
        for (int r = 0; r < DMSH_C2_SEP_SLOTS; r++) { uint64_t h = tx[DMSH_SEPTEX_SLOT0 + r]; uint32_t v = (uint32_t)h; if (pool) v = c2_based(s, v, 1, 1); memcpy(d + DMSH_C2_SEPTEX + DMSH_C2_ROW * r, &v, 4); }
        for (int r = 0; r < DMSH_C2_SEP_SLOTS; r++) { uint64_t h = s->samp[st][r]; uint32_t v = (uint32_t)h; if (pool) v = c2_based(s, v, 0, 1); memcpy(d + DMSH_C2_SAMP + DMSH_C2_ROW * r, &v, 4); }
    }
}

void vka_support_fill(uint8_t *d, size_t n) {
    memset(d, 0, n);
    for (size_t o = 192; o + 4 <= n && o < 192 + 16 * 73; o += 16) { const float one = 1.0f; memcpy(d + o, &one, 4); }   // render_scale[73] (nvn_mtl.m support_buf)
}
