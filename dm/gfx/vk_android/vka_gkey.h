// What a graphics pipeline is made from beyond its shaders and layout (vka_pso.c), free of Vulkan so the prewarm list's unit test (dm/host/tests/t_android_pwlist.c)
// can read it: zero-filled, then compared bytewise. Formats and enums are VkFormat / Vk* values. The prewarm list (vka_pwlist.h) stores keys as these bytes, with a
// fingerprint of this layout (vka_pw_layout): a change here makes older lists, the profiles' shipped seed lists among them, unreadable (t_android_pwlist checks them)
#ifndef VKA_GKEY_H
#define VKA_GKEY_H
#include <stdint.h>
typedef struct {   // what a graphics pipeline is made from beyond its shaders and layout: zero-filled, then compared bytewise
    uint32_t cfmt[8], dfmt, sfmt;     // attachment formats (VK_FORMAT_UNDEFINED = none)
    uint8_t ncolor, samples, topo, poly_mode, depth_clamp, a2c, logic_en, logic_op, gl_depth, fs_variant, alpha_func, gs_fx;   // fs_variant: DMSH_VK_MOD_*; alpha_func: NVN_ALPHA_FUNC_* or 0; gs_fx: 1 = the geometry module with the claim (vka_shader_gs_module)
    uint32_t vin_u, vin_s;            // float vertex inputs fed UINT / SINT formats: retyped in the vertex module (vka_spvpatch.c), by location
    uint8_t patch_cp, tess_mode, pad_tess[2];   // patch size and NVN2 execution modes, using the old padding
    uint64_t tex_u[5], tex_s[5];      // float textures and images bound to UINT / SINT texture views: retyped in their stage's module (vka_shader_tex_module), by binding range
                                      // (DMSH_VK_STAGE_BINDINGS each: vertex or mesh, tess control or task, tess evaluation, geometry, fragment) and binding in it
    struct { uint8_t en, src, dst, op, srca, dsta, opa, mask; } att[8];
    uint16_t adv[8];                  // [re4-batch2-v1] advanced blend per attachment: NVN mode (6 bits) | adv_npm<<6 | adv_ovl<<7; 0 = ordinary
    uint32_t sample_mask;             // [re4-batch2-v1] NVN SetSampleMask (0xffffffff = all)
    uint32_t cons_dilate_bits;        // [re4-batch2-v1] conservative dilate float bits
    uint8_t conservative, provoking, float_clamp, pad_b2;  // conservative 0 off, 1 overestimate, 2 underestimate; [re4-batch4-v1] provoking 0 first / 1 last, float_clamp the game's SetFloatBlendClamp (in the old padding: offsets unchanged)
    uint32_t vin_static;              // no vertex input dynamic state: the attributes and bindings below are part of the pipeline
    struct { uint32_t fmt, offset; uint8_t binding, used, pad[2]; } va[32];   // by location
    struct { uint32_t stride, divisor; uint8_t used, pad[3]; } vb[33];         // by binding (stream; VI.zb = the default buffer of inputs no attribute feeds, vka_vdef.h)
} vka_gkey;
_Static_assert(__builtin_offsetof(vka_gkey, patch_cp) == 60 && __builtin_offsetof(vka_gkey, tex_u) == 64, "patch size uses only the old padding");
#endif
