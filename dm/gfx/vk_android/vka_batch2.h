#pragma once
// [re4-batch2-v1] Cumulative counters for the batch fix (vka_shader.c prints them every 300 frames).
// Defined in vka_bind.c so the host walker test links without the whole replay.
#include <stdatomic.h>
#include <stdint.h>
enum {
    VKA_B2_FCOMP_HALF, VKA_B2_FCOMP_FAILOPEN, VKA_B2_DESC_REPEAT, VKA_B2_SAMP_REPEAT,
    VKA_B2_BORDER_CUSTOM, VKA_B2_BORDER_FALLBACK, VKA_B2_MIRROR_BORDER,
    VKA_B2_CLEAR_MASKED_COLOR, VKA_B2_CLEAR_MASKED_TEX, VKA_B2_CLEAR_MASKED_SKIP,
    VKA_B2_ADV_EXT, VKA_B2_ADV_FALLBACK, VKA_B2_SAMPLE_MASK, VKA_B2_SAMPLE_MASK_FALLBACK,
    VKA_B2_CONSERVATIVE, VKA_B2_CONSERVATIVE_FALLBACK,
    VKA_B2_TILED_QUEUED, VKA_B2_TILED_RECORDED, VKA_B2_TILED_SKIP_UNSAFE, VKA_B2_TILED_SKIP_SHAPE,
    VKA_B2_TILED_IMAGE_COMP, VKA_B2_TILED_STORE, VKA_B2_TILED_COPY,
    VKA_B2_PUSH_DEFERRED, VKA_B2_MESH_SEEN, VKA_B2_CLEAR_MASKED_STENCIL,
    VKA_B4_MIRROR_MODE2, VKA_B4_ADV_ZERO_SRC, VKA_B4_PROVOKING_FIRST, VKA_B4_PROVOKING_LAST,
    VKA_B4_PROVOKING_FALLBACK, VKA_B4_FLOAT_CLAMP, VKA_B4_FLOAT_CLAMP_DRAW,   // [re4-batch4-v1]
    // [re4-gsfirst-v1] GS-first barycentric, feedback pass ends, FS NonUniform, compute retry, tiled reasons
    VKA_GF_BARY_FLAT_IGNORED, VKA_GF_BARY_FLAT_FALLBACK, VKA_GF_BARY_GS_DRAWS,
    VKA_GF_FB_END, VKA_GF_FB_POOL_UNKNOWN, VKA_GF_NONUNIFORM_MARKED,
    VKA_GF_CS_RETRY_OK, VKA_GF_CS_RETRY_FAIL, VKA_GF_CS_SKIP_FAILED,
    VKA_GF_TILED_SKIP_NOT_WANTED, VKA_GF_TILED_SKIP_ELIG_SHAPE, VKA_GF_TILED_SKIP_ELIG_OWN,
    VKA_GF_TILED_REC_KIND, VKA_GF_TILED_REC_PIPELINE, VKA_GF_TILED_REC_NO_STORAGE,
    VKA_GF_TILED_REC_RANGE, VKA_GF_TILED_REC_GEOM, VKA_GF_TILED_REC_SCRATCH,
    // [re4-clue2-v1] CI78 verdict batch: per-primitive-input pixel shaders drawn through a vertex shader,
    // and the two env A/Bs (provoking flip, sparse-null fill) counted so a log proves they were on
    VKA_C2_FLAT1_PS_DRAWS, VKA_C2_PROVOKING_FLIP_DRAWS, VKA_C2_SPARSE_FILL_BINDS, VKA_B2_N
};
extern _Atomic uint64_t vka_batch2_counts[VKA_B2_N];
static inline void vka_b2_inc(int i) { atomic_fetch_add_explicit(&vka_batch2_counts[i], 1, memory_order_relaxed); }
static inline void vka_b2_add(int i, uint64_t n) { if (n) atomic_fetch_add_explicit(&vka_batch2_counts[i], n, memory_order_relaxed); }
