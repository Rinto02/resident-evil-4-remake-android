// [re4-gpuprof-v4] Vulkan pipeline-statistics results are returned in bit order (least significant bit first), not in the order the
// mask expression was written. CI28 appended the geometry bits at the end and read them as slots 5/6, so its "geometry
// primitives" was really fragment invocations and its "fragment" was clipping invocations. These indices are the bit order:
// IA primitives 0x02, VS invocations 0x04, GS invocations 0x08, GS primitives 0x10, clipping invocations 0x20,
// clipping primitives 0x40, fragment invocations 0x80. The host test pins the mapping against the bit values.
#pragma once

enum {
    VKA_PS_INPUT_PRIMS = 0,
    VKA_PS_VERTEX_INV = 1,
    VKA_PS_GEOMETRY_INV = 2,
    VKA_PS_GEOMETRY_PRIMS = 3,
    VKA_PS_CLIP_INV = 4,
    VKA_PS_CLIP_PRIMS = 5,
    VKA_PS_FRAGMENT_INV = 6,
    VKA_PS_COUNT = 7,
};
