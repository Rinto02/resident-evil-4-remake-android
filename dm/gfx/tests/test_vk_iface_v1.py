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
OP_FCONVERT = 115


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


class SplitArrayIo(unittest.TestCase):
    """The indexed array split per location: dynamic and constant index loads/stores dispatched."""

    def vs_dynamic(self):
        # vec4[32] output at 0; a dynamic index from a vec4 input's x bit-cast, a whole store through it,
        # a constant-index component store, and a dynamic component load kept alive in the vec4 output at 40
        main, void, fn, f32, vec4, u32, c32, arr = 1, 2, 3, 4, 5, 6, 7, 8
        ptr_arr, ptr_vec, ptr_f, out_arr, out_vec, in_vec = 9, 10, 11, 12, 13, 14
        c1, one, idx_v, idx, chain, chain_c, chain_l, val, loaded, bc = 15, 16, 17, 18, 19, 20, 21, 22, 23, 24
        body = [ins(spv.OP_CAPABILITY, 1), ins(OP_MEMORY_MODEL, 0, 1),
                ins(spv.OP_ENTRY_POINT, 0, main, *spv.lit_string('main'), out_arr, out_vec, in_vec),
                ins(spv.OP_DECORATE, out_arr, spv.DEC_LOCATION, 0),
                ins(spv.OP_DECORATE, out_vec, spv.DEC_LOCATION, 40),
                ins(spv.OP_DECORATE, in_vec, spv.DEC_LOCATION, 41),
                ins(spv.OP_TYPE_VOID, void), ins(OP_TYPE_FUNCTION, fn, void),
                ins(spv.OP_TYPE_FLOAT, f32, 32), ins(spv.OP_TYPE_VECTOR, vec4, f32, 4),
                ins(spv.OP_TYPE_INT, u32, 32, 0), ins(spv.OP_CONSTANT, u32, c32, 32),
                ins(spv.OP_CONSTANT, u32, c1, 1),
                ins(OP_TYPE_ARRAY, arr, vec4, c32),
                ins(spv.OP_TYPE_POINTER, ptr_arr, spv.SC_OUTPUT, arr),
                ins(spv.OP_TYPE_POINTER, ptr_vec, spv.SC_OUTPUT, vec4),
                ins(spv.OP_TYPE_POINTER, 25, spv.SC_INPUT, vec4),
                ins(spv.OP_TYPE_POINTER, ptr_f, spv.SC_OUTPUT, f32),
                ins(spv.OP_VARIABLE, ptr_arr, out_arr, spv.SC_OUTPUT),
                ins(spv.OP_VARIABLE, ptr_vec, out_vec, spv.SC_OUTPUT),
                ins(spv.OP_VARIABLE, 25, in_vec, spv.SC_INPUT),
                ins(spv.OP_FUNCTION, void, main, 0, fn), ins(spv.OP_LABEL, 30),
                ins(spv.OP_LOAD, vec4, idx_v, in_vec),
                ins(spv.OP_COMPOSITE_EXTRACT, f32, one, idx_v, 0),
                ins(124, u32, idx, one),                                   # OpBitcast: a dynamic index
                ins(spv.OP_ACCESS_CHAIN, ptr_vec, chain, out_arr, idx),
                ins(spv.OP_STORE, chain, idx_v),                           # dynamic whole store
                ins(spv.OP_ACCESS_CHAIN, ptr_f, chain_c, out_arr, c1, c1),
                ins(spv.OP_STORE, chain_c, one),                           # constant component store
                ins(spv.OP_ACCESS_CHAIN, ptr_f, chain_l, out_arr, idx, c1),
                ins(spv.OP_LOAD, f32, loaded, chain_l),                    # dynamic component load
                ins(80, vec4, bc, loaded, loaded, loaded, loaded),        # OpCompositeConstruct
                ins(spv.OP_STORE, out_vec, bc),
                ins(spv.OP_RETURN), ins(spv.OP_FUNCTION_END)]
        return module(0, body)

    def test_split_dispatches(self):
        m = spv.Module(self.vs_dynamic())
        self.assertEqual(spv.split_array_io(m), (1, 0))
        self.assertEqual(m.io_locations(spv.SC_OUTPUT), set(range(32)) | {40})
        self.assertTrue(all(m.array_len(t) == 1 for _, t in m.io(spv.SC_OUTPUT).values()))
        validate(self, m.data())

    def test_split_then_init_outputs(self):
        m = spv.Module(self.vs_dynamic())
        spv.split_array_io(m)
        self.assertEqual(spv.init_outputs(m, extra_locations=(5, 33)), [33])
        validate(self, m.data())


class Batch2Split(unittest.TestCase):
    """[re4-batch2-v1] The split is exact-shape only; PS_INPUTS are base locations; repair classes."""

    def mutated(self, fn):
        data, _ = vs_array_output()
        w = list(struct.unpack(f'<{len(data) // 4}I', data))
        fn(w)
        return struct.pack(f'<{len(w)}I', *w)

    def test_base_locations_no_pads(self):
        data, _ = vs_array_output()
        m = spv.Module(data)
        self.assertEqual(m.io_base_locations(spv.SC_OUTPUT), {0, 40})
        self.assertEqual(spv.split_array_io(m), (1, 0))
        self.assertEqual(m.io_base_locations(spv.SC_OUTPUT), {0, 40})   # dm_io1..31 add no pads
        self.assertEqual(delta.spv_batch2_classes(m.data()), {'split'})
        validate(self, m.data())

    def test_refusals(self):
        def nonvec(w):   # vec4[16]: not the exact shape
            for i in range(5, len(w)):
                if w[i] & 0xffff == 43 and w[i + 3] == 32:
                    w[i + 3] = 16
        def footprint(w):   # the vec4 output inside 0..31
            for i in range(5, len(w)):
                if w[i] & 0xffff == 71 and w[i + 3] == 40:
                    w[i + 3] = 5
        def deco(w):   # Component decoration on the array: not allowlisted
            for i in range(5, len(w)):
                if w[i] & 0xffff == 71 and w[i + 3] == 40:
                    w[i + 1], w[i + 2], w[i + 3] = 11, 31, 0
                    return
        for name, fn in (('nonvec', nonvec), ('footprint', footprint), ('deco', deco)):
            with self.subTest(name=name):
                m = spv.Module(self.mutated(fn))
                self.assertEqual(spv.split_array_io(m), (0, 1))
        data, _ = vs_array_output()
        m = spv.Module(data)
        m.ins.insert(3, ins(spv.OP_NAME, 99, *spv.lit_string('dm_pv0'))); m.names[99] = 'dm_pv0'
        self.assertEqual(spv.split_array_io(m), (1, 0), '[re4-batch4-v1] dm_pv present: still splits')
        self.assertIn('nonvec', delta.spv_batch2_classes(self.mutated(nonvec)))
        self.assertIn('vec4_32', delta.spv_batch2_classes(data))

    def test_opposite_direction_io_splits(self):
        # [re4-batch4-v1] a vertex input at location 0 against the output array at 0..31 is not an overlap
        # (batch2 refused nearly every split on it); a same-direction output at 5 still refuses (above)
        m = spv.Module(self.vs_dynamic_opposite())
        self.assertEqual(spv.split_array_io(m), (1, 0))
        self.assertEqual(m.io_locations(spv.SC_OUTPUT), set(range(32)) | {40})
        validate(self, m.data())

    def vs_dynamic_opposite(self):
        data = SplitArrayIo().vs_dynamic()
        w = list(struct.unpack(f'<{len(data) // 4}I', data))
        for i in range(5, len(w)):   # the input's Location 41 -> 0, opposite the output array
            if w[i] & 0xffff == 71 and w[i + 3] == 41:
                w[i + 3] = 0
        return struct.pack(f'<{len(w)}I', *w)

    def test_deriv_class_and_tranche(self):
        # [re4-batch4-v1] a folded OpDPdx is the deriv repair class; the tranche caps at the quarter
        data, _ = vs_array_output()
        w = list(struct.unpack(f'<{len(data) // 4}I', data))
        w += [4 << 16 | 207, 4, 30, 30]   # OpDPdx (synthetic: the scan reads opcodes only)
        self.assertIn('deriv', delta.spv_batch2_classes(struct.pack(f'<{len(w)}I', *w)))
        self.assertNotIn('deriv', delta.spv_batch2_classes(data))
        closure = {f'{i:016x}' for i in range(8451)}   # CI48's closure of 42,313 (quarter 10,578)
        deriv = {f'{i:016x}' for i in range(8000, 14000)}
        take, deferred = delta.deriv_tranche(closure, deriv, 42313)
        self.assertEqual(len(closure | take), 10578)
        self.assertEqual(deferred, len(deriv - closure) - len(take))
        take, deferred = delta.deriv_tranche(closure, deriv & closure, 42313)
        self.assertEqual((take, deferred), (set(), 0))

    def test_alpha_half_class(self):
        half = ps_colour([ins(spv.OP_TYPE_FLOAT, 10, 16), ins(spv.OP_TYPE_VECTOR, 11, 10, 4)], 11, caps=(9,))
        self.assertIn('alpha_half', delta.spv_batch2_classes(half))
        m = spv.Module(half)
        self.assertTrue(spv.alpha_test(m, 7))
        self.assertNotIn('alpha_half', delta.spv_batch2_classes(m.data()))   # repaired: not reselected


if __name__ == '__main__':
    unittest.main()
