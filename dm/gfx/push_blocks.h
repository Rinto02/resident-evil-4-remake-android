// NVN2 push constants, all of their blocks (nvnCommandBufferPushGraphicsConstants / PushComputeConstants). The ABI header (nvn/dmsh_abi.h, part of the
// translation chain) names one block, DMSH_PUSH_SIZE bytes at c[DMSH_PUSH_BANK]; the translator maps every further block behind it (graphics: block 0 shared,
// then a stage's own entries at block 1 vertex, 2 hull / mesh, 3 domain, 4 geometry, 5 pixel; compute: blocks 0 and 1), so the host state is the whole
// c[24] space, not one block. This header is the runtime's alone, outside the chain: the sizes are derived from the ABI's block, never restated.
//
// The API word before the offset is the block index, measured (the [re4-diag-v2] push census, hle_nvn.c: graphics words 0, 1 and 5 with offsets inside a
// block, compute 0 and 1, against shaders reading graphics blocks 0/1/2/3/4/5 and compute 0/1). Ignoring it, as the host did, wrote every block over
// block 0 and left the stages' own entries zero. A word, offset or size outside that shape is dropped whole, never clamped into a wrong block.
#pragma once
#include <stdint.h>
#include "nvn/dmsh_abi.h"

#define DM_PUSH_BLOCKS_GFX 6
#define DM_PUSH_BLOCKS_CS 2
#define DM_PUSH_SIZE_GFX (DM_PUSH_BLOCKS_GFX * DMSH_PUSH_SIZE)   // the graphics c[24] space (0x600)
#define DM_PUSH_SIZE_CS (DM_PUSH_BLOCKS_CS * DMSH_PUSH_SIZE)     // the compute one (0x200), the first bytes of a DM_PUSH_SIZE_GFX state
// A storage buffer whose address the game pushed: the build records it as SBUF_UBO of uniform slot c[3 + reg], so c[24] is reg 21, and its byte offset
// already holds the block (the translator's c[24] space). No uniform slot of a game is 21 (slots are 0..15). [re4-imgpush-v2] A storage image whose
// handle the game pushed takes the same sentinel as IMG_UBO reg 21 (vk_android_build.py ubo_img, bank 24): the handle word is in the push space itself
#define DM_PUSH_SBUF_UBO_REG (DMSH_PUSH_BANK - 3)

static inline int dm_push_blocks(int compute) { return compute ? DM_PUSH_BLOCKS_CS : DM_PUSH_BLOCKS_GFX; }
static inline uint32_t dm_push_logical_size(int compute) { return (uint32_t)(compute ? DM_PUSH_SIZE_CS : DM_PUSH_SIZE_GFX); }
// One plain push call decoded to its byte offset in the whole c[24] space (*total = word * block + offset): 1 = taken, 0 = not that shape (a word past
// the kind's blocks, an offset outside a block, or bytes straddling a block boundary). Pure, so the host test checks it without a game
static inline int dm_push_decode(int compute, uint64_t word, uint64_t off, uint64_t n, uint32_t *total) {
    if (word >= (uint64_t)dm_push_blocks(compute) || off >= DMSH_PUSH_SIZE || n > DMSH_PUSH_SIZE - off) return 0;
    if (total) *total = (uint32_t)(word * DMSH_PUSH_SIZE + off);
    return 1;
}
// A recorded push (its offset already the whole space's, hle_nvn.c) at replay: inside the kind's logical size, without the sum wrapping. The replay
// copies and stamps its state only then, so a record of another shape changes nothing
static inline int dm_push_replay_ok(int compute, uint32_t off, uint32_t n) {
    uint32_t lim = dm_push_logical_size(compute);
    return off <= lim && n <= lim - off;
}

// The [re4-push-v1] proof counters (vka_exec.c logs them bounded: every 300 frames and with a GPU hang; counts only, no addresses). Record side
// (hle_nvn.c): plain pushes accepted by kind and block, and the ones dropped as not that shape (the deferred pair is censused there, not here)
typedef struct { uint64_t accepted[2][DM_PUSH_BLOCKS_GFX], invalid[2]; } dm_push_stats;
void dm_push_stats_get(dm_push_stats *out);
uint64_t dm_push_deferred_count(void);   // [re4-batch2-v1] deferred push calls censused (hle_nvn.c), not recorded
// Bind side (vk_android/vka_bind.c): SBUF_UBO reg DM_PUSH_SBUF_UBO_REG walks by kind (0 graphics, 1 compute), the address word nonzero, zero, or the
// record's offset outside the kind's logical size. first[2][3]: of the nonzero addresses, one walk in 64 sampled for the class of the first word at the
// bound address (0 unreadable, 1 zero, 2 nonzero; counts only, never the word or the address), so a c[24] address naming empty or absent memory is
// told from one naming live data without a line a draw
typedef struct { uint64_t seen[2], nonzero[2], zero[2], oob[2], first[2][3]; } dm_push_reg21_stats;
void dm_push_reg21_stats_get(dm_push_reg21_stats *out);
// Bind side (vk_android/vka_bind.c): [re4-imgpush-v2] IMG_UBO reg DM_PUSH_SBUF_UBO_REG walks by kind (0 graphics, 1 compute), the pushed handle word
// nonzero, zero, or the record's offset outside the kind's logical size. Counts only, never the handle
typedef struct { uint64_t seen[2], nonzero[2], zero[2], oob[2]; } dm_imgpush_stats;
void dm_imgpush_stats_get(dm_imgpush_stats *out);
