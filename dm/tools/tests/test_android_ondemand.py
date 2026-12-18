"""[re4-ondemand-v1] A generated profile plays without a whole repair closure: code-only Prepare
(code + split deriving the private tables, shaders built while playing), Play on an older library
with the layer filling it, and the host treating changed-class shaders (vec4[32] IO, derivative
pixel shaders) as missing so only those asked for are rebuilt. Source-gate test: the device
behaviour itself needs the phone log ([re4-ondemand-v1] line + layer builds)."""
import pathlib, unittest
R = pathlib.Path(__file__).resolve().parents[3]
def src(p): return (R / p).read_text()
class OnDemand(unittest.TestCase):
    def test_pack_gates_allow_generated(self):
        t = src('android/app/src/main/java/dev/nxnative/android/Pack.java')
        self.assertIn('boolean shaderLayerFills', t)
        self.assertNotIn('prof != null && !prof.generated() && libraryOf(dir) == null && playableLibrary', t)
        self.assertNotIn('prof != null && !prof.generated() && ShaderLibs.onDemand', t)
    def test_job_codeonly_keeps_split(self):
        t = src('android/app/src/ondevice/java/dev/nxnative/android/Job.java')
        self.assertNotIn('if (on && generated()) return', t)
        self.assertIn('s.equals("split") && !generated()', t)
        self.assertNotIn('if (generated() || codeOnly()', t)   # canSkipShaders
    def test_pack_step_optional_for_generated(self):
        t = src('android/app/src/ondevice/java/dev/nxnative/android/PackService.java')
        self.assertNotIn('if (gen == null && j.codeOnly())', t)
        self.assertIn('if (!j.codeOnly()) j.stepState("shaders", "pending")', t)
    def test_host_signature_drop(self):
        t = src('dm/gfx/vk_android/vka_shader.c')
        self.assertIn('DM_VK_LAYER_DROP_SIG', t)
        self.assertIn('[re4-ondemand-v1]', t)
        self.assertIn('sig_drop(en)', t)
    def test_launcher_sets_drop_and_keeps_requests(self):
        t = src('android/app/src/main/java/dev/nxnative/android/GameActivity.java')
        self.assertIn('DM_VK_LAYER_DROP_SIG=1', t)
        self.assertIn('runLayer && !dropSig ? LayerGuard.dropCovered', t)
    def test_env_registered(self):
        self.assertIn('DM_VK_LAYER_DROP_SIG\t', src('docs/env_switches.tsv'))
if __name__ == '__main__':
    unittest.main()
