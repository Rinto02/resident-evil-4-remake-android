"""[re4-iface-v1] Array interface shapes in the Android Vulkan build tools (vk_android_spv.py / vk_android_delta.py):
a vec4[32] array output is initialised whole and takes no dm_pad inside its footprint, io_locations expands an
array's locations, a half vec4 colour 0 takes the alpha test (vec3 / integer colour 0 do not), and the repair
scan recognises the vec4[32] array IO. Synthetic SPIR-V assembled here, word by word; spirv-val checks the
results where SPIRV-Tools is on PATH (skipped without it)."""
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / 'tools'))
import vk_android_spv as spv  # noqa: E402
import vk_android_delta as delta  # noqa: E402

OP_MEMORY_MODEL, OP_TYPE_FUNCTION, OP_TYPE_STRUCT, OP_TYPE_ARRAY = 14, 33, 30, 28
OP_FCONVERT = 109


def ins(op, *words):
    return [(1 + len(words)) << 16 | op, *words]


def module(model, body):
    words = [0x07230203, 0x00010000, 0, 64, 0]
    for x in body:
        words += x
    return struct.pack(f'<{len(words)}I', *words)


def vs_array_output():
    """A vertex shader with a vec4[32] output at location 0 and a vec4 output at location 40."""
    main, void, fn, f32, vec4, u32, c32, arr = 1, 2, 3, 4, 5, 6, 7, 8
    ptr_arr, ptr_vec, out_arr, out_vec = 9, 10, 11, 12
    body = [ins(spv.OP_CAPABILITY, 1), ins(OP_MEMORY_MODEL, 0, 1),
            ins(spv.OP_ENTRY_POINT, 0, main, *spv.lit_string('main'), out_arr, out_vec),
            ins(spv.OP_DECORATE, out_arr, spv.DEC_LOCATION, 0),
            ins(spv.OP_DECORATE, out_vec, spv.DEC_LOCATION, 40),
            ins(spv.OP_TYPE_VOID, void), ins(OP_TYPE_FUNCTION, fn, void),
            ins(spv.OP_TYPE_FLOAT, f32, 32), ins(spv.OP_TYPE_VECTOR, vec4, f32, 4),
            ins(spv.OP_TYPE_INT, u32, 32, 0), ins(spv.OP_CONSTANT, u32, c32, 32),
            ins(OP_TYPE_ARRAY, arr, vec4, c32),
            ins(spv.OP_TYPE_POINTER, ptr_arr, spv.SC_OUTPUT, arr),
            ins(spv.OP_TYPE_POINTER, ptr_vec, spv.SC_OUTPUT, vec4),
            ins(spv.OP_VARIABLE, ptr_arr, out_arr, spv.SC_OUTPUT),
            ins(spv.OP_VARIABLE, ptr_vec, out_vec, spv.SC_OUTPUT),
            ins(spv.OP_FUNCTION, void, main, 0, fn), ins(spv.OP_LABEL, 20),
            ins(spv.OP_RETURN), ins(spv.OP_FUNCTION_END)]
    return module(0, body), out_arr


def ps_colour(colour_type_words, colour_type, caps=()):
    """A pixel shader writing colour 0 of the given type, with the support buffer present."""
    main, void, fn, u32, sb_struct, ptr_sb, sb, ptr_out, out = 1, 2, 3, 4, 5, 6, 7, 8, 9
    body = [ins(spv.OP_CAPABILITY, 1), *[ins(spv.OP_CAPABILITY, c) for c in caps], ins(OP_MEMORY_MODEL, 0, 1),
            ins(spv.OP_ENTRY_POINT, 4, main, *spv.lit_string('main'), out),
            ins(spv.OP_EXECUTION_MODE, main, 7),
            ins(spv.OP_NAME, sb, *spv.lit_string('support_buffer')),
            ins(spv.OP_DECORATE, out, spv.DEC_LOCATION, 0),
            ins(spv.OP_DECORATE, sb, spv.DEC_DESCRIPTOR_SET if hasattr(spv, 'DEC_DESCRIPTOR_SET') else 34, 0),
            ins(spv.OP_DECORATE, sb, 33, 0),   # Binding
            ins(spv.OP_TYPE_VOID, void), ins(OP_TYPE_FUNCTION, fn, void),
            ins(spv.OP_TYPE_INT, u32, 32, 0), ins(OP_TYPE_STRUCT, sb_struct, u32),
            *colour_type_words,
            ins(spv.OP_TYPE_POINTER, ptr_sb, spv.SC_UNIFORM, sb_struct),
            ins(spv.OP_TYPE_POINTER, ptr_out, spv.SC_OUTPUT, colour_type),
            ins(spv.OP_VARIABLE, ptr_sb, sb, spv.SC_UNIFORM),
            ins(spv.OP_VARIABLE, ptr_out, out, spv.SC_OUTPUT),
            ins(spv.OP_FUNCTION, void, main, 0, fn), ins(spv.OP_LABEL, 20),
            ins(spv.OP_RETURN), ins(spv.OP_FUNCTION_END)]
    return module(4, body)


def validate(test, data):
    exe = shutil.which('spirv-val')
    if not exe:
        test.skipTest('no spirv-val')
    with tempfile.NamedTemporaryFile(suffix='.spv') as f:
        f.write(data); f.flush()
        r = subprocess.run([exe, f.name], capture_output=True, text=True)
        test.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class ArrayOutputs(unittest.TestCase):
    def test_io_locations_expands_the_footprint(self):
        data, _ = vs_array_output()
        m = spv.Module(data)
        self.assertEqual(m.io_locations(spv.SC_OUTPUT), set(range(32)) | {40})

    def test_init_outputs_pads_outside_the_footprint_only(self):
        data, out_arr = vs_array_output()
        m = spv.Module(data)
        added = spv.init_outputs(m, extra_locations=(1, 5, 33))
        self.assertEqual(added, [33])   # 1 and 5 are array elements, never pads
        names = [m.names.get(x[1], '') for x in m.ins if x[0] & 0xffff == spv.OP_NAME]
        self.assertNotIn('dm_pad1', names)
        self.assertNotIn('dm_pad5', names)
        stores = [x for x in m.ins if x[0] & 0xffff == spv.OP_STORE]
        self.assertIn(out_arr, [x[1] for x in stores])   # the array output is initialised whole
        validate(self, m.data())

    def test_repair_scan_recognises_vec4_32_io(self):
        data, _ = vs_array_output()
        self.assertTrue(delta.spv_vec4_32_io(data))
        self.assertFalse(delta.spv_vec4_32_io(ps_colour([ins(spv.OP_TYPE_FLOAT, 10, 32),
                                                         ins(spv.OP_TYPE_VECTOR, 11, 10, 4)], 11)))


class AlphaShapes(unittest.TestCase):
    def test_half_vec4_takes_the_test(self):
        data = ps_colour([ins(spv.OP_TYPE_FLOAT, 10, 16), ins(spv.OP_TYPE_VECTOR, 11, 10, 4)], 11, caps=(9,))   # Float16
        m = spv.Module(data)
        self.assertTrue(spv.alpha_test(m, 7))
        self.assertIn(OP_FCONVERT, [x[0] & 0xffff for x in m.ins])   # the half alpha widened
        validate(self, m.data())

    def test_float_vec4_still_takes_the_test(self):
        data = ps_colour([ins(spv.OP_TYPE_FLOAT, 10, 32), ins(spv.OP_TYPE_VECTOR, 11, 10, 4)], 11)
        m = spv.Module(data)
        self.assertTrue(spv.alpha_test(m, 7))
        validate(self, m.data())

    def test_vec3_and_integer_colour_do_not(self):
        vec3 = ps_colour([ins(spv.OP_TYPE_FLOAT, 10, 32), ins(spv.OP_TYPE_VECTOR, 11, 10, 3)], 11)
        self.assertFalse(spv.alpha_test(spv.Module(vec3), 7))
        ivec4 = ps_colour([ins(spv.OP_TYPE_VECTOR, 11, 4, 4)], 11)   # u32 is id 4 in ps_colour
        self.assertFalse(spv.alpha_test(spv.Module(ivec4), 7))


if __name__ == '__main__':
    unittest.main()
