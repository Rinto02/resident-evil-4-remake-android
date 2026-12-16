"""Per-vertex pixel-shader inputs for the Android Vulkan library (vk_android_spv.py per_vertex_inputs): the translator's flat dm_pv<location>_<vertex> vec4s at
Location 64 + 3 * location + vertex become one PerVertexKHR array of three vec4s at that location, a whole load through an access chain to its vertex and a
component chain with the vertex in front. Synthetic SPIR-V assembled here, word by word: no game shader, no spirv-as; spirv-val checks the result where
SPIRV-Tools is on PATH (skipped without it)."""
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

OP_MEMORY_MODEL, OP_TYPE_FUNCTION, OP_COMPOSITE_CONSTRUCT = 14, 33, 80
DEC_FLAT, CAP_SHADER, ORIGIN_UPPER_LEFT = 14, 1, 7
EXT = 'SPV_KHR_fragment_shader_barycentric'


def ins(op, *words):
    return [(1 + len(words)) << 16 | op, *words]


def build(vertices=(0, 1, 2), location=1, conflict=False, ordinary_only=False, bary=False, locations=None, names=None, copy=False):
    """(SPIR-V bytes, the ids a test names) of a pixel shader writing colour 0 from the per-vertex inputs of `vertices` at `location` (vertex 0 loaded whole,
    vertex 1 by a component access chain, vertex 2 by an in-bounds one), or from one ordinary input there (ordinary_only), or with an ordinary input there as
    well (conflict). locations / names override a vertex's Location / name; copy uses a per-vertex pointer by OpCopyObject; bary declares the barycentric
    extension and capability already, as a shader reading the barycentric built-ins does"""
    n = [1]
    def new():
        n[0] += 1; return n[0] - 1
    main, void, fn, f32, vec4, i32 = new(), new(), new(), new(), new(), new()
    ptr_in, ptr_out, ptr_float, c0, c2, out = new(), new(), new(), new(), new(), new()
    pv = {v: new() for v in vertices}
    ordinary = new() if conflict or ordinary_only else None
    ids = {'main': main, 'vec4': vec4, 'ptr_in': ptr_in, 'ptr_float': ptr_float, 'out': out, 'pv': pv, 'ordinary': ordinary, 'chains': {}}
    interface = [*pv.values(), *([ordinary] if ordinary else []), out]
    w = [ins(spv.OP_CAPABILITY, CAP_SHADER)]
    if bary: w += [ins(spv.OP_CAPABILITY, spv.CAP_FRAGMENT_BARYCENTRIC_KHR), ins(spv.OP_EXTENSION, *spv.lit_string(EXT))]
    w += [ins(OP_MEMORY_MODEL, 0, 1),   # Logical, GLSL450
          ins(spv.OP_ENTRY_POINT, 4, main, *spv.lit_string('main'), *interface),
          ins(spv.OP_EXECUTION_MODE, main, ORIGIN_UPPER_LEFT),
          ins(spv.OP_NAME, main, *spv.lit_string('main'))]
    for v, var in pv.items():
        w.append(ins(spv.OP_NAME, var, *spv.lit_string((names or {}).get(v, f'dm_pv{location}_{v}'))))
    for v, var in pv.items():
        w += [ins(spv.OP_DECORATE, var, DEC_FLAT),
              ins(spv.OP_DECORATE, var, spv.DEC_LOCATION, (locations or {}).get(v, spv.PER_VERTEX_BASE + 3 * location + v))]
    if ordinary: w.append(ins(spv.OP_DECORATE, ordinary, spv.DEC_LOCATION, location))
    w += [ins(spv.OP_DECORATE, out, spv.DEC_LOCATION, 0),
          ins(spv.OP_TYPE_VOID, void), ins(OP_TYPE_FUNCTION, fn, void), ins(spv.OP_TYPE_FLOAT, f32, 32),
          ins(spv.OP_TYPE_VECTOR, vec4, f32, 4), ins(spv.OP_TYPE_INT, i32, 32, 1),
          ins(spv.OP_TYPE_POINTER, ptr_in, spv.SC_INPUT, vec4), ins(spv.OP_TYPE_POINTER, ptr_out, spv.SC_OUTPUT, vec4),
          ins(spv.OP_TYPE_POINTER, ptr_float, spv.SC_INPUT, f32),
          ins(spv.OP_CONSTANT, i32, c0, 0), ins(spv.OP_CONSTANT, i32, c2, 2)]
    w += [ins(spv.OP_VARIABLE, ptr_in, var, spv.SC_INPUT) for var in pv.values()]
    if ordinary: w.append(ins(spv.OP_VARIABLE, ptr_in, ordinary, spv.SC_INPUT))
    w += [ins(spv.OP_VARIABLE, ptr_out, out, spv.SC_OUTPUT),
          ins(spv.OP_FUNCTION, void, main, 0, fn), ins(spv.OP_LABEL, new())]
    if copy and pv: w.append(ins(spv.OP_COPY_OBJECT, ptr_in, new(), next(iter(pv.values()))))
    whole, scalars = None, []
    if ordinary_only:
        whole = new(); w.append(ins(spv.OP_LOAD, vec4, whole, ordinary))
    for v in vertices:
        if v == 0:
            whole = ids['whole_load'] = new(); w.append(ins(spv.OP_LOAD, vec4, whole, pv[v])); continue
        op, comp = (spv.OP_ACCESS_CHAIN, c2) if v == 1 else (spv.OP_IN_BOUNDS_ACCESS_CHAIN, c0)
        chain = ids['chains'][v] = new(); w.append(ins(op, ptr_float, chain, pv[v], comp))
        scalars.append(new()); w.append(ins(spv.OP_LOAD, f32, scalars[-1], chain))
    s = scalars[0] if scalars else None
    for x in scalars[1:]:
        y = new(); w.append(ins(spv.OP_FADD, f32, y, s, x)); s = y
    if whole is not None and s is not None:
        r = new(); w.append(ins(spv.OP_COMPOSITE_INSERT, vec4, r, s, whole, 0))
    elif whole is not None:
        r = whole
    else:
        r = new(); w.append(ins(OP_COMPOSITE_CONSTRUCT, vec4, r, s, s, s, s))
    w += [ins(spv.OP_STORE, out, r), ins(spv.OP_RETURN), ins(spv.OP_FUNCTION_END)]
    words = [spv.MAGIC, 0x10300, 0, n[0], 0] + [x for y in w for x in y]
    return struct.pack('<%dI' % len(words), *words), ids


def consts(m, x):
    """The integer values of an access chain's indices"""
    return [m.consts[i][1][0] for i in x[4:]]


def by_result(m, result):
    return next(x for x in m.ins if len(x) > 2 and x[2] == result and x[0] & 0xffff in
                (spv.OP_LOAD, spv.OP_ACCESS_CHAIN, spv.OP_IN_BOUNDS_ACCESS_CHAIN))


class PerVertex(unittest.TestCase):
    def rewritten(self, **kw):
        data, ids = build(**kw); m = spv.Module(data)
        return m, ids, spv.per_vertex_inputs(m)

    def test_three_vertices_one_per_vertex_array(self):
        m, ids, done = self.rewritten()
        self.assertEqual(done, [1])
        self.assertEqual(sorted(m.io(spv.SC_INPUT)), [1])
        var, t = m.io(spv.SC_INPUT)[1]
        self.assertNotIn(var, ids['pv'].values())
        self.assertEqual(m.decos[var][spv.DEC_LOCATION], [1])
        self.assertIn(spv.DEC_PER_VERTEX_KHR, m.decos[var])
        self.assertNotIn(DEC_FLAT, m.decos[var], 'a per-vertex input is not interpolated: Flat is not carried over')
        self.assertEqual(m.op(t), spv.OP_TYPE_ARRAY)
        self.assertEqual(m.types[t][2], ids['vec4'])
        self.assertEqual(m.consts[m.types[t][3]][1], [3], 'an array of the three vertices')
        for old in ids['pv'].values():
            self.assertNotIn(old, m.vars); self.assertNotIn(old, m.names); self.assertNotIn(old, m.decos); self.assertNotIn(old, m.interface())
        self.assertIn(var, m.interface())
        self.assertFalse([x for x in m.names.values() if x.startswith('dm_pv')])
        self.assertEqual(sorted(spv.Module(m.data()).io(spv.SC_INPUT)), [1], 'the words read back as the same module')

    def test_uses(self):
        m, ids, _ = self.rewritten()
        var = m.io(spv.SC_INPUT)[1][0]
        whole = by_result(m, ids['whole_load'])   # the whole vec4 of vertex 0: loaded through a chain to that vertex
        chain = by_result(m, whole[3])
        self.assertEqual((chain[0] & 0xffff, chain[1], chain[3], consts(m, chain)), (spv.OP_ACCESS_CHAIN, ids['ptr_in'], var, [0]))
        for v, op, want in ((1, spv.OP_ACCESS_CHAIN, [1, 2]), (2, spv.OP_IN_BOUNDS_ACCESS_CHAIN, [2, 0])):
            x = by_result(m, ids['chains'][v])   # a component chain, its vertex in front of the component
            self.assertEqual((x[0] & 0xffff, x[1], x[3], consts(m, x)), (op, ids['ptr_float'], var, want))

    def test_some_vertices_only(self):
        for vertices in ((0, 1), (2,)):
            m, _, done = self.rewritten(vertices=vertices)
            self.assertEqual(done, [1])
            var, t = m.io(spv.SC_INPUT)[1]
            self.assertIn(spv.DEC_PER_VERTEX_KHR, m.decos[var])
            self.assertEqual(m.consts[m.types[t][3]][1], [3], 'the array is the triangle, however many vertices the shader reads')

    def test_extension_and_capability_once(self):
        for bary in (False, True):
            m, _, _ = self.rewritten(bary=bary)
            self.assertEqual(m.caps.count(spv.CAP_FRAGMENT_BARYCENTRIC_KHR), 1)
            self.assertEqual(m.exts.count(EXT), 1)

    def test_refusals_change_nothing(self):
        for kw, why in (({'conflict': True}, 'also an ordinary fragment input'),
                        ({'locations': {0: 68}}, 'Location 68, not 67'),
                        ({'names': {0: 'dm_pv1_3'}}, 'not dm_pv<location>_<vertex 0-2>'),
                        ({'names': {0: 'uv'}}, 'past the attributes'),
                        ({'copy': True}, 'not a load or an access chain')):
            data, _ = build(**kw); m = spv.Module(data)
            with self.assertRaisesRegex(ValueError, why):
                spv.per_vertex_inputs(m)
            self.assertEqual(m.data(), data, f'{kw}: a refusal leaves the module as it was')

    def test_no_per_vertex_unchanged(self):
        data, _ = build(vertices=(), ordinary_only=True); m = spv.Module(data)
        self.assertEqual(spv.per_vertex_inputs(m), [])
        self.assertEqual(m.data(), data)

    @unittest.skipUnless(shutil.which('spirv-val'), 'needs SPIRV-Tools')
    def test_spirv_val(self):
        for kw in ({}, {'vertices': (2,)}, {'bary': True}):
            m, _, _ = self.rewritten(**kw)
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / 'a.spv'; p.write_bytes(m.data())
                r = subprocess.run(['spirv-val', '--target-env', 'vulkan1.3', str(p)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f'{kw}: ' + r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
