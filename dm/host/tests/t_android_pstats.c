// [re4-gpuprof-v4] The pipeline-statistics slot indices must follow Vulkan bit order (see vka_pstats.h):
// sorting the requested statistic bits ascending gives the result slots. CI28 read geometry from slots 5/6 and
// reported fragment invocations as geometry primitives; this pins every index to its bit's rank.
#include <assert.h>
#include <stdio.h>
#include "../../gfx/vk_android/vka_pstats.h"

int main(void) {
    // VkQueryPipelineStatisticFlagBits values for the seven statistics the profiler requests.
    const struct { unsigned bit; int slot; } want[] = {
        {0x02, VKA_PS_INPUT_PRIMS},     // INPUT_ASSEMBLY_PRIMITIVES
        {0x04, VKA_PS_VERTEX_INV},      // VERTEX_SHADER_INVOCATIONS
        {0x08, VKA_PS_GEOMETRY_INV},    // GEOMETRY_SHADER_INVOCATIONS
        {0x10, VKA_PS_GEOMETRY_PRIMS},  // GEOMETRY_SHADER_PRIMITIVES
        {0x20, VKA_PS_CLIP_INV},        // CLIPPING_INVOCATIONS
        {0x40, VKA_PS_CLIP_PRIMS},      // CLIPPING_PRIMITIVES
        {0x80, VKA_PS_FRAGMENT_INV},    // FRAGMENT_SHADER_INVOCATIONS
    };
    assert(VKA_PS_COUNT == 7);
    for (int i = 0; i < 7; i++) {
        int rank = 0;
        for (int j = 0; j < 7; j++) rank += want[j].bit < want[i].bit;
        assert(want[i].slot == rank);
    }
    puts("t_android_pstats ok");
    return 0;
}
