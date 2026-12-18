"""GSR2's colour range ([re4-gsr2-range-v1]): an LDR float DLSS input runs past 1 (RE4: flags 0xa, no IsHDR),
and FSR 1/RCAS preserve that range, so GSR2 must too. Convert stores Co/Cg unclamped and upscale clamps the
decoded scene colour to 1 only when the tonemap ran, else 65504 (gsr2/gsr2_ycocg.h, whose round trip
dm/host/tests/t_android_dlsstm.c proves). Both shaders compile at build time: upscale's words used to be
precompiled in gsr2/vka_gsr2_spv.h, where a source edit could silently not ship, so that must not come back."""
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[3]
GSR2 = REPO / 'dm/gfx/vk_android/gsr2'


def read(path):
    return path.read_text(encoding='utf-8')


class Gsr2Range(unittest.TestCase):
    def test_convert_chroma_unclamped(self):
        src = read(GSR2 / 'gsr2_convert.comp')
        self.assertIn('#include "gsr2_ycocg.h"', src)
        self.assertIn('gsr2_co(c.x, c.y, c.z) - 0.5', src)
        self.assertIn('gsr2_cg(c.x, c.y, c.z) - 0.5', src)
        self.assertNotIn('clamp(0.5 * c.x', src)   # the old Co 0..1 clamp
        self.assertNotIn('clamp(Y + Co', src)      # the old Cg 0..1 clamp

    def test_upscale_scene_range(self):
        src = read(GSR2 / 'gsr2_upscale.comp')
        self.assertIn('#include "gsr2_ycocg.h"', src)
        self.assertIn('clamp(rgb, 0.0, gsr2_scene_hi(params.tm))', src)
        self.assertNotIn(', 0.0, 1.0), 0.0));', src)   # the old scene 0..1 clamp

    def test_scene_hi_matches_rcas(self):
        self.assertIn('tm != 0 ? 1.0f : 65504.0f', read(GSR2 / 'gsr2_ycocg.h'))
        self.assertIn('clamp(c, 0.0, pc.itm != 0 ? 1.0 : 65504.0)',
                      read(REPO / 'dm/gfx/vk_android/fsr/dlss_rcas.comp'))

    def test_upscale_compiled_at_build_time(self):
        cmake = read(GSR2 / 'convert_shader.cmake')
        self.assertIn('gsr2_upscale.comp', cmake)
        self.assertIn('gsr2_upscale_words.h', cmake)
        self.assertIn('gsr2_ycocg.h', cmake)
        self.assertEqual(cmake.count('-DGSR2_GLSL=1'), 2)   # glslang leaves __VERSION__ undefined (CI34)
        self.assertNotIn('vka_gsr2_upscale', read(GSR2 / 'vka_gsr2_spv.h'))   # no stale precompiled words
        dlss = read(REPO / 'dm/gfx/vk_android/vka_dlss.c')
        self.assertIn('#include "gsr2_upscale_words.h"', dlss)
        self.assertIn('[re4-gsr2-range-v1] GSR2 range preserved', dlss)   # the sparse proof log


if __name__ == '__main__':
    unittest.main()
