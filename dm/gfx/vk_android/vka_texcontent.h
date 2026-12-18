// which texture first used as a sample takes its content from its pool storage (vka_tex.c storage_mode), as pure logic, free of Android and Vulkan so a unit
// test on Linux can check it (dm/host/tests/t_android_texcontent.c).
// On a Switch a texture is its storage: what the CPU wrote there is what the GPU reads. The replay keeps images in memory of its own, so the CPU's content must be
// copied in, and what says the storage holds it differs by NVN generation:
//   Switch 2 (NVN2): memory is coherent (the driver's FlushMappedRange and FlushTexels are bare returns), so a sampled texture's content is its storage at its first
//   use and after: the storage may still be empty then and the CPU fills it later (the rule tracks it and re-uploads on the CPU's writes).
//   Switch 1 (NVN1): the game's writes can sit in the CPU cache, and the host sees the storage only when the game flushes (storage_mode keeps the flush path). The
//   rule takes the storage only where the CPU has written it, shown by data in the storage at the first use. An all-zero storage keeps the old behaviour (GPU
//   content): Switch 1 games ran with cleared images, and a reused pool slot's leftover bytes are not the new texture's content. Measured on FINAL FANTASY XII THE
//   ZODIAC AGE's target rings (2026-11-20): a 128x128 RGBA8 texture in a CPU_CACHED | GPU_CACHED | COMPRESSIBLE pool, stored by the CPU before its first use,
//   never flushed: the host made a zero image and every target circle and line drew transparent.
// The exclusions: IMAGE, the two LINEAR flags and SPARSE have content rules of their own (their formats and uses: storage_mode and the entries above).
// [re4-pooltex-v1] COMPRESSIBLE (UBWC: the GPU may store the texture compressed) used to keep out on NVN2 whatever the storage held (kartnative's rule), and a
// block-compressed format kept out of this rule entirely (storage_mode's compressed branch tracks it, but that branch also excludes COMPRESSIBLE): a sampled
// COMPRESSIBLE texture, block-compressed or not, whose pool storage already held data was made as a zero image and never uploaded (RE4: dark materials with
// every other suspect cleared). Data in the storage at the first sample is the evidence, as on NVN1: with it, the texture is tracked from its storage; without
// it, it stays a zero image but armed (vka_tc_pooltex_arm), so a later fill reaches it through the dirty tracking or a sampled hit (vka_tc_pooltex_recontent).
// The caller passes the real has_data only for a COMPRESSIBLE texture (the scan is not paid for the rest, whose NVN2 rule needs no data) and passes 0 for one
// while DM_VK_POOLTEX=0, which is the old rule. On NVN1 the flag never kept a texture out (FINAL FANTASY XII flags its whole UI pool and these textures
// COMPRESSIBLE, pool flags 0xa4, texture flags 0x8), and a block-compressed format stays out there as before.
#ifndef VKA_TEXCONTENT_H
#define VKA_TEXCONTENT_H
#include "../nvn/include/nvn.h"

// nvn2: a Switch 2 game's coherent NVN (vka_tex.c vka_nvn2). texflags: the texture's NVN_TEXTURE_FLAGS, poolflags: its pool's NVN_MEMORY_POOL_FLAGS (nvn.h).
// has_layout: the texture carries a packaged layout; compressed_fmt: a block-compressed format (its own rule, except [re4-pooltex-v1] above); fmt_kind: the
// format's class, 3 and up is depth / stencil, never CPU content; sampled: the texture's first use is a sample; has_data: the storage holds non-zero bytes
// at that first use (consulted on NVN1, and on NVN2 only for a COMPRESSIBLE texture)
static inline int vka_tc_sampled_content(int nvn2, unsigned texflags, unsigned poolflags, int has_layout, int compressed_fmt, int fmt_kind, int sampled, int has_data) {
    if (!sampled || has_layout || fmt_kind >= 3) return 0;
    if (compressed_fmt && !(nvn2 && (texflags & NVN_TEXTURE_FLAGS_COMPRESSIBLE) && has_data)) return 0;
    if (poolflags & (NVN_MEMORY_POOL_FLAGS_CPU_NO_ACCESS | NVN_MEMORY_POOL_FLAGS_VIRTUAL)) return 0;
    if (texflags & (NVN_TEXTURE_FLAGS_IMAGE | NVN_TEXTURE_FLAGS_LINEAR | NVN_TEXTURE_FLAGS_LINEAR_RENDER_TARGET | NVN_TEXTURE_FLAGS_SPARSE)) return 0;
    if (nvn2) return !(texflags & NVN_TEXTURE_FLAGS_COMPRESSIBLE) || has_data;
    return has_data;
}

// [re4-pooltex-v1] An empty COMPRESSIBLE texture first used as a sample on NVN2: its image is made as zeros (ST_ZERO) but armed, its storage tracked, so the
// fill that comes later is uploaded instead of the zeros being kept for the image's life. pooltex: DM_VK_POOLTEX; gpu_over: an image the GPU drew into lies
// over the same storage (its content is the GPU's, never the storage's). A block-compressed format arms too: it is the shape storage_mode's other branches
// leave out. The caller has already decided the image would otherwise be ST_ZERO.
static inline int vka_tc_pooltex_arm(int nvn2, int pooltex, unsigned texflags, unsigned poolflags, int has_layout, int fmt_kind, int sampled, int has_data, int gpu_over) {
    if (!nvn2 || !pooltex || !sampled || has_data || gpu_over || has_layout || fmt_kind >= 3) return 0;
    if (!(texflags & NVN_TEXTURE_FLAGS_COMPRESSIBLE)) return 0;
    if (poolflags & (NVN_MEMORY_POOL_FLAGS_CPU_NO_ACCESS | NVN_MEMORY_POOL_FLAGS_VIRTUAL)) return 0;
    if (texflags & (NVN_TEXTURE_FLAGS_IMAGE | NVN_TEXTURE_FLAGS_LINEAR | NVN_TEXTURE_FLAGS_LINEAR_RENDER_TARGET | NVN_TEXTURE_FLAGS_SPARSE)) return 0;
    return 1;
}

// [re4-pooltex-v1] An armed image sampled again, its storage now holding data the dirty tracking and the GPU-write log did not already re-upload (a fill
// through a path neither saw): take the content from the storage now. Never once the GPU has written the image, its pool is gone, or the switch is off.
static inline int vka_tc_pooltex_recontent(int armed, int pooltex, int gpu_owned, int pool_dead, int sampled_hit, int has_data) {
    return armed && pooltex && !gpu_owned && !pool_dead && sampled_hit && has_data;
}
#endif
