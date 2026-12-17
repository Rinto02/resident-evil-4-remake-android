// The DLSS stand-in's tonemap decision (vka_dlss.c, fsr/dlss_prep.comp, gsr2/gsr2_convert.comp, fsr/dlss_rcas.comp):
// the game's DLSS flags and pre-exposure (NGX: flag 1 IsHDR, the colour already multiplied by the pre-exposure), which
// the stand-in used to ignore -- it always tonemapped c / (1 + max(c)) as if HDR with pre-exposure 1, so an LDR input
// (RE4: flags 0xa, pre-exposure 1.0) was compressed into the history/YCoCg and expanded again, and an HDR input with a
// pre-exposure other than 1 came back scaled by it. Now: the internal picture is tonemap(c * pre-exposure) for HDR and
// c * pre-exposure for LDR, and RCAS undoes both (inverse tonemap when it ran, then / pre-exposure), so the output is
// the input's range either way. DM_VK_DLSS_TM: -1 (default) follows IsHDR, 0 never tonemaps, 1 always (A/B)
// (t_android_dlsstm)
#ifndef VKA_DLSS_TM_H
#define VKA_DLSS_TM_H
#include <math.h>

#define VKA_DLSS_F_ISHDR 1u   // NGX IsHDR in the DLSS network flags (hle_nvn.c, vka_exec.c dlss_eval)

typedef struct { int tm; float preexp, inv_preexp; } vka_dlss_tm;

// flags: the network's; pre_exposure: the evaluation's; env_tm: DM_VK_DLSS_TM (-1 auto, 0 off, 1 on)
static inline vka_dlss_tm vka_dlss_tm_of(unsigned flags, float pre_exposure, int env_tm) {
    vka_dlss_tm t;
    t.tm = env_tm > 0 ? 1 : env_tm == 0 ? 0 : (flags & VKA_DLSS_F_ISHDR) != 0;
    float e = pre_exposure;
    if (!(e > 0.0f) || !isfinite(e)) e = 1.0f;   // 0, negative, NaN, infinite: no scale the game can have meant
    if (e < 1.0f / 65536.0f) e = 1.0f / 65536.0f;
    if (e > 65536.0f) e = 65536.0f;
    t.preexp = e;
    t.inv_preexp = 1.0f / e;
    return t;
}
#endif
