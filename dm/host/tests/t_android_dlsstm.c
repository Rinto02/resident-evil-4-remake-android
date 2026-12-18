// The DLSS stand-in's tonemap decision (vka_dlss_tm.h): IsHDR and the pre-exposure honoured, DM_VK_DLSS_TM's override,
// and a pre-exposure that cannot be meant (0, negative, NaN, infinite) read as 1. The tonemap/inverse pair the shaders
// run (c * e / (1 + max(c * e)), then c / (1 - max(c)) / e) is the identity on the input's range
#include <stdio.h>
#include <math.h>
#include "../../gfx/vk_android/vka_dlss_tm.h"
#include "../../gfx/vk_android/gsr2/gsr2_ycocg.h"   // [re4-gsr2-range-v1]: the shaders' own encode/decode

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    // RE4's evaluation as logged: flags 0xa (MVLowRes | DepthInverted, LDR), pre-exposure 1.0 -> no tonemap, no scale
    vka_dlss_tm t = vka_dlss_tm_of(0xa, 1.0f, -1);
    CHECK(t.tm == 0 && t.preexp == 1.0f && t.inv_preexp == 1.0f, "LDR pre-exposure 1: tm %d preexp %g", t.tm, t.preexp);
    t = vka_dlss_tm_of(0xb, 2.5f, -1);   // IsHDR set
    CHECK(t.tm == 1 && t.preexp == 2.5f && fabsf(t.inv_preexp - 0.4f) < 1e-6f, "HDR: tm %d preexp %g inv %g", t.tm, t.preexp, t.inv_preexp);
    CHECK(vka_dlss_tm_of(0xb, 1.0f, 0).tm == 0, "DM_VK_DLSS_TM=0 forces off");
    CHECK(vka_dlss_tm_of(0xa, 1.0f, 1).tm == 1, "DM_VK_DLSS_TM=1 forces on");
    for (float e = -1.0f; e <= 0.0f; e += 1.0f)
        CHECK(vka_dlss_tm_of(1, e, -1).preexp == 1.0f, "pre-exposure %g read as 1", e);
    CHECK(vka_dlss_tm_of(1, NAN, -1).preexp == 1.0f, "NaN pre-exposure read as 1");
    CHECK(vka_dlss_tm_of(1, INFINITY, -1).preexp == 1.0f, "infinite pre-exposure read as 1");
    CHECK(vka_dlss_tm_of(1, 1e30f, -1).preexp == 65536.0f, "a huge pre-exposure clamped");
    // the shaders' pair, in float, over HDR values and pre-exposures: back to the input
    for (float e = 0.25f; e <= 16.0f; e *= 2.0f)
        for (float c = 0.0f; c <= 64.0f; c = c ? c * 1.7f : 0.01f) {
            float m = c * e / (1.0f + c * e);                    // tonemap of the scaled colour (max channel = c here)
            float back = m / (1.0f - m) / e;                     // RCAS: inverse tonemap, then unscale
            CHECK(fabsf(back - c) <= 0.001f * (1.0f + c), "round trip c %g e %g -> %g", c, e, back);
        }
    // GSR2's YCoCg round trip ([re4-gsr2-range-v1]): exact past 1, where convert's old 0..1 chroma clamp and
    // upscale's old 0..1 scene clamp truncated an LDR float picture (e.g. (4, 2, 0) came back (1, 1, 1) after
    // both clamps: desaturated, dark). Stored chroma is Co/Cg - 0.5, as the RGBA16F images hold it
    CHECK(gsr2_scene_hi(1) == 1.0f && gsr2_scene_hi(0) == 65504.0f, "scene hi: tonemapped 1, LDR 65504 (RCAS's clamp)");
    static const float rgb[][3] = {{0, 0, 0}, {0.2f, 0.4f, 0.9f}, {1, 1, 1}, {4, 2, 0}, {0.2f, 3, 0.1f}, {10, 0.5f, 8},
                                   {5, 5, 5}, {0, 0, 7}, {64, 32, 1}, {1000, 2, 900}, {65504, 0, 0}, {0, 65504, 0}};
    for (unsigned i = 0; i < sizeof rgb / sizeof *rgb; i++) {
        float r = rgb[i][0], g = rgb[i][1], b = rgb[i][2];
        float y = gsr2_y(r, g, b), co = gsr2_co(r, g, b) - 0.5f, cg = gsr2_cg(r, g, b) - 0.5f;
        float tol = 0.001f * (1.0f + r + g + b);
        CHECK(fabsf(gsr2_dec_r(y, co, cg) - r) <= tol && fabsf(gsr2_dec_g(y, co, cg) - g) <= tol && fabsf(gsr2_dec_b(y, co, cg) - b) <= tol,
              "YCoCg round trip (%g, %g, %g) -> (%g, %g, %g)", r, g, b, gsr2_dec_r(y, co, cg), gsr2_dec_g(y, co, cg), gsr2_dec_b(y, co, cg));
        CHECK(fabsf(co) <= 32752.5f && fabsf(cg) <= 32752.5f, "stored chroma of (%g, %g, %g) inside half's range: %g %g", r, g, b, co, cg);
    }
    if (fails) { printf("t_android_dlsstm: %d failures\n", fails); return 1; }
    printf("t_android_dlsstm: ok\n");
    return 0;
}
