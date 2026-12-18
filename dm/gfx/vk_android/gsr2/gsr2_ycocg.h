// GSR2's YCoCg encode/decode and scene range, shared by gsr2_convert.comp, gsr2_upscale.comp (GLSL, via
// GL_GOOGLE_include_directive) and the host test (dm/host/tests/t_android_dlsstm.c, C), so the round trip the
// test proves is the one the shaders run. [re4-gsr2-range-v1]
//
// The colour that reaches convert is c * pre-exposure, tonemapped c / (1 + max(c)) only for an HDR input
// (vka_dlss_tm.h). An LDR input (RE4: flags 0xa, no IsHDR) is a float picture whose values run past 1, and
// FSR 1's prep/EASU and RCAS preserve that range (dlss_rcas.comp clamps to 65504, half's finite max, when
// no tonemap ran). GSR2 did not: convert clamped Co and Cg to 0..1 (exact only while |R - B| <= 1 and
// |G - (R + B) / 2| <= 1, so saturated bright colour came back desaturated with invented channels) and
// upscale clamped the decoded scene colour to 0..1, truncating everything the game's post chain expected
// above 1. The YCoCg and history images are RGBA16F, so nothing needs the 0..1 packing upstream's
// 11/11/10 form did: Co/Cg are stored unclamped (offset by 0.5, as before) and the scene colour is
// clamped to 1 only when the tonemap ran, else to 65504, matching RCAS. For c in 0..65504 the stored
// chroma stays within +-32752.5, inside half's finite range; the encode/decode pair below is exact.
#ifndef GSR2_YCOCG_H
#define GSR2_YCOCG_H
#ifdef GSR2_GLSL   // the shaders (convert_shader.cmake passes -DGSR2_GLSL=1; glslang leaves __VERSION__ undefined)
#define GSR2_FN
#else
#define GSR2_FN static inline
#endif

GSR2_FN float gsr2_y(float r, float g, float b) { return 0.25f * (r + 2.0f * g + b); }
GSR2_FN float gsr2_co(float r, float g, float b) { return 0.5f + 0.5f * r - 0.5f * b; }              // stored as Co - 0.5
GSR2_FN float gsr2_cg(float r, float g, float b) { return gsr2_y(r, g, b) + gsr2_co(r, g, b) - r; }  // stored as Cg - 0.5
// Decode from the stored (Y, Co - 0.5, Cg - 0.5)
GSR2_FN float gsr2_dec_r(float y, float co, float cg) { return y + co - cg; }
GSR2_FN float gsr2_dec_g(float y, float co, float cg) { return y + cg; }
GSR2_FN float gsr2_dec_b(float y, float co, float cg) { return y - co - cg; }
// The scene colour's upper clamp: the tonemapped picture is 0..1; an LDR float picture keeps its range
// (dlss_rcas.comp's clamp, so GSR2 and FSR 1 hand RCAS the same range)
GSR2_FN float gsr2_scene_hi(int tm) { return tm != 0 ? 1.0f : 65504.0f; }

#undef GSR2_FN
#endif
