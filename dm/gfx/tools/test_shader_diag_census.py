#!/usr/bin/env python3
# Synthetic tests for the shader diagnostic census [re4-diag-v2]: dmsh_build.py job_for's NVN2 stage bank and compute push-block-1 layout element,
# shader_split.py's mesh per-primitive rejected mask, and vk_android_build.py's aggregate census and OpImageTexelPointer facts. No game files:
# every record, header, reflection and SPIR-V module below is made up. The three tools are scripts (a profile, a chain header and a package
# before any function runs), so the functions are taken from their source by name, as vk_android_build.py borrows job_for itself.
# Usage: python3 dm/gfx/tools/test_shader_diag_census.py
import ast, collections, contextlib, io, os, re, struct, sys, tempfile, types, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dmsh_abi as abi, vk_android_spv as spv


def take(fname, names, namespace):
    with open(os.path.join(HERE, fname)) as f: tree = ast.parse(f.read(), fname)
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    exec(compile(ast.Module(body=[fns[n] for n in names], type_ignores=[]), fname, 'exec'), namespace)
    return namespace


def job_for():
    ampere = types.SimpleNamespace(is_nvn2=lambda ctl: True, c1_segment=lambda ctl, code: b'', inst_len=lambda ctl: 0x40)
    return take('dmsh_build.py', ('job_for',), {'os': os, 'struct': struct, 'sys': sys, 'dmsh_ampere': ampere, 'FACTS': {}})['job_for']


def nvn2_record():
    ctl = bytearray(0x100)
    ctl[:4] = bytes.fromhex('34127698')
    ctl[0xa9], ctl[0xaa] = 2, 3            # push block 0 / 1 words
    ctl[0xb1:0xb6] = bytes((4, 5, 6, 7, 8))
    struct.pack_into('<H', ctl, 0xba, 0x290)
    return bytes(0x38) + bytes(0x40) + bytes(ctl)


class StageBank(unittest.TestCase):
    def job(self, stage):
        with tempfile.TemporaryDirectory() as w:
            return job_for()('0' * 16, f'{stage}_synthetic.bin', nvn2_record(), w)[0]

    def test_graphics_stage_banks(self):
        self.assertEqual({s: self.job(s)['stage_bank'] for s in ('vs', 'hs', 'ms', 'ds', 'gs', 'ps')},
                         {'vs': 25, 'hs': 26, 'ms': 26, 'ds': 27, 'gs': 28, 'ps': 29})

    def test_compute_and_task_have_no_stage_bank(self):
        self.assertNotIn('stage_bank', self.job('cs'))
        self.assertNotIn('stage_bank', self.job('ts'))

    def test_compute_layout_eighth_element_is_push_block_1_bytes(self):
        # counts, size, push block 0 bytes (2 words), separate textures/samplers, then push block 1 bytes (control +0xaa: 3 words)
        self.assertEqual(self.job('cs')['nvn2_cs'], [4, 5, 6, 0x290, 8, 7, 8, 12])


class MeshMask(unittest.TestCase):
    def setUp(self):
        self.ns = take('shader_split.py', ('mesh_prim_rejected', 'mesh_facts'), {'struct': struct})

    def facts(self, second):
        ctl = bytearray(0x68)
        struct.pack_into('<HH', ctl, 0x58, 32, 0); struct.pack_into('<HH', ctl, 0x60, 64, 32)
        ctl[0x5f] = 3; struct.pack_into('<I', ctl, 0x64, 0x80)
        code = bytearray(0x80); code[0x35] = 0xf0   # position alone in the program's own header
        with contextlib.redirect_stdout(io.StringIO()):
            return self.ns['mesh_facts']('0' * 16, 'ms', bytes(ctl), bytes(code) + bytes(second), {}, set())

    def test_rejected_bytes_and_bits_1_to_3(self):
        h = bytearray(0x50); h[0x30], h[0x35], h[0x36], h[0x46], h[0x4f] = 1, 0xf5, 0xff, 3, 0x80
        self.assertEqual(self.ns['mesh_prim_rejected'](bytes(h)), [[0x30, 1], [0x35, 4], [0x46, 3], [0x4f, 0x80]])   # bit 0 is the primitive id, known

    def test_refused_program_keeps_the_mask_and_no_layout(self):
        h = bytearray(0x50); h[0x35], h[0x46], h[0x48] = 0xf5, 3, 1
        f = self.facts(h)
        self.assertNotIn('mesh', f)
        self.assertEqual(f['mesh_prim_rejected'], [[0x35, 4], [0x46, 3], [0x48, 1]])

    def test_primitive_id_plane_is_first(self):
        h = bytearray(0x50); h[0x35], h[0x36] = 1, 0x0f   # the primitive id, then one generic vector
        self.assertEqual(self.facts(h)['mesh'], [64, 32, 0, 0, 1, 2, 3, -1, 141, 4, 5, 6, 7])
        h = bytearray(0x50); h[0x35] = 1   # the primitive id alone: no generic location
        self.assertEqual(self.facts(h)['mesh'], [64, 32, 0, 0, 1, 2, 3, -1, 141])

    def test_clean_program_is_unchanged(self):
        h = bytearray(0x50); h[0x36] = 0x0f   # one generic vector per primitive
        f = self.facts(h)
        self.assertIn('mesh', f)
        self.assertNotIn('mesh_prim_rejected', f)


def census_ns():
    return take('vk_android_build.py', ('diag_error_group', 'image_texel_facts', 'diag_census_lines'),
                {'re': re, 'collections': collections, 'abi': abi, 'spv': spv, 'DIAG': '[re4-diag-v2]'})


class Census(unittest.TestCase):
    def setUp(self):
        self.ns = census_ns()
        sep_slots = 25 << 16 | 2                       # texture bank 2, separate sampler bank 24
        sep_handle = 1 << 28 | 0x140 << 14 | 0x10      # type 1, sampler word 0x140 (push block 5), texture word 0x10
        refl = {'key': 'a' * 16, 'stage': 'ps', 'drv_reads': {'24': {'offsets': [0, 0x500, 0x510], 'dynamic': True}}, 'bindings': [
            {'name': 'fp_s0', 'kind': abi.KIND_SBUF_UBO, 'reg': 21, 'off': 0x500, 'flags': 1, 'desc': 7, 'count': 1},
            {'name': 'fp_s1', 'kind': abi.KIND_SBUF, 'reg': None, 'off': 0, 'flags': 8, 'desc': 7, 'count': 1,
             'cb_slot': 0, 'cb_offset': 0x123, 'sbuf_index': 1},
            {'name': 'fp_s3', 'kind': abi.KIND_SBUF, 'reg': None, 'off': 0, 'flags': 9, 'desc': 7, 'count': 1},   # a resumed cache: no cb fields kept
            {'name': 'fp_s2', 'kind': abi.KIND_GMEM_MAP, 'reg': None, 'off': 0, 'flags': 1, 'desc': 7, 'count': 1},
            {'name': 'fp_t2d_cb24_140', 'kind': abi.KIND_UNKNOWN, 'reg': None, 'off': 0, 'flags': 0, 'desc': 1, 'count': 1},
            {'name': f'fp_t2d_cb{sep_slots}_{sep_handle:X}', 'kind': abi.KIND_TEX, 'reg': 0, 'off': 0, 'flags': 0, 'desc': 1, 'count': 1},
            {'name': 'fp_i_cb24_40', 'kind': abi.KIND_UNKNOWN, 'reg': None, 'off': 0, 'flags': 2, 'desc': 3, 'count': 1,
             'dim': {'dim': 1, 'type': [32, 0]}},
            {'name': 'fp_t2d_cb0_40000000', 'kind': abi.KIND_TEX_POOL, 'reg': None, 'off': 0, 'flags': 0, 'desc': 2, 'count': 33},
        ]}
        bank = "Ampere 123 at 0x{at:x}: constant bank c[{b}], which is not this stage's buffer bank ({w})"
        self.results = [
            ('a' * 16, 'ok', '', (refl, [])),
            ('b' * 16, 'translation failed', bank.format(at=0x100, b=29, w='0' * 32), None),
            ('c' * 16, 'translation failed', bank.format(at=0x9999, b=29, w='f' * 32), None),
            ('d' * 16, 'translation failed', bank.format(at=0x20, b=25, w='1' * 32), None),
            ('e' * 16, 'translation failed', 'Ampere 123 at 0x40: stage buffer bank c[29] read at 0x120, past its push block (' + '2' * 32 + ')', None),
            ('f' * 16, 'spirv-val failed', 'error: line 77: OpImageTexelPointer %12 format [texel Rg32ui/32 x2]', None),
            ('1' * 16, 'spirv-val failed', 'error: line 9: OpImageTexelPointer %3 format', None),
            ('2' * 16, 'translation failed', 'mesh program without a mesh layout', None),
        ] + [(f'{i:016x}', 'translation failed', f'synthetic reason {i}', None) for i in range(3, 15)]   # past any top ten
        self.stage_of = {'a' * 16: 'ps', 'b' * 16: 'ps', 'c' * 16: 'ps', 'd' * 16: 'vs', 'e' * 16: 'ps', 'f' * 16: 'cs',
                         '1' * 16: 'cs', '2' * 16: 'ms', **{f'{i:016x}': 'vs' for i in range(3, 15)}}
        self.facts = {'2' * 16: {'mesh_prim_rejected': [[0x35, 4], [0x46, 3]]},
                      '9' * 16: {'mesh_prim_rejected': [[0x30, 1]]}}   # not built here: not counted
        self.lines = self.ns['diag_census_lines'](self.results, self.stage_of, self.facts, 1, 2, 8)
        self.text = '\n'.join(self.lines)

    def test_every_group_unmasked_and_aggregated(self):
        self.assertIn('[re4-diag-v2] failure groups:', self.text)
        self.assertIn("fail [translation failed] 2 (ps=2) Ampere 123 at 0x#: constant bank c[29], which is not this stage's buffer bank (<inst>)", self.text)
        self.assertIn('constant bank c[25]', self.text)
        self.assertIn('read at 0x120, past its push block', self.text)   # the offset in the reason is not an address to mask
        for i in range(3, 15): self.assertIn(f'synthetic reason {i}', self.text)
        self.assertNotIn('f' * 32, self.text)
        self.assertIn('rejected banks (stage x actual bank, from the failure text): ps c[29] not-stage-bank=2, ps c[29] past-push-block=1, vs c[25] not-stage-bank=1', self.text)

    def test_truncated_instruction_words_still_group(self):
        g = self.ns['diag_error_group']
        self.assertEqual(g('NotSupportedException: Ampere 123 at 0x10: a long reason c[29] (' + 'a' * 20),
                         g('NotSupportedException: Ampere 123 at 0x999: a long reason c[29] (' + 'b' * 24))

    def test_bindings(self):
        self.assertIn('c[24] push reads ps: block 0: rows=1 shaders=1, block 5: rows=2 shaders=1; highest constant offset 0x510; computed index in 1 shaders', self.text)
        self.assertIn('ps SBUF_UBO reg=21 bank=c[24] block=5 rw=True bindings=1 shaders=1', self.text)
        self.assertIn('ps SBUF slot-not-decoded', self.text)
        self.assertIn('no-slot SBUF by translator cb_slot/cb_offset: ps cb_slot=0 cb_offset=291 index=1 reg=None rw=False bindings=1 shaders=1', self.text)
        self.assertIn('ps cb_slot=none cb_offset=none index=none reg=None rw=True bindings=1 shaders=1', self.text)
        self.assertIn('texture/image bank=c[24] block=5', self.text)
        self.assertIn('separate-sampler bank=c[24] block=5', self.text)
        self.assertIn('storage-image', self.text)
        self.assertIn('gmem-map use: ps GMEM_MAP rw=True bindings=1 shaders=1', self.text)
        self.assertIn('TEX_POOL (handle traced to no bank)', self.text)
        self.assertIn('image-atomic bindings built: ps kind=? dim=1 type=[32, 0]', self.text)

    def test_texel_and_mesh(self):
        self.assertIn('OpImageTexelPointer validation failures (declared format/scalar): cs Rg32ui/32bit pointers=2 shaders=1', self.text)
        self.assertIn('without a declared format in the error: cs=1', self.text)
        self.assertIn('mesh per-primitive rejected bits: 1 programs, 1 distinct masks', self.text)
        self.assertIn('mesh rejected bytes: 0x35=0x04 in 1, 0x46=0x03 in 1', self.text)
        self.assertIn('0x35.b2 in 1', self.text)
        self.assertIn('mesh rejected mask x1: 0x35=0x04 0x46=0x03', self.text)
        self.assertNotIn('0x30', self.text)


class TexelFacts(unittest.TestCase):
    def test_declared_format_and_width_through_an_access_chain(self):
        def ins(op, *words): return [(1 + len(words)) << 16 | op, *words]
        words = [spv.MAGIC, 0x10300, 0, 16, 0]
        words += ins(spv.OP_TYPE_INT, 2, 32, 0)
        words += ins(spv.OP_TYPE_IMAGE, 3, 2, 1, 0, 0, 0, 2, 35)       # storage image, Rg32ui
        words += ins(spv.OP_TYPE_POINTER, 4, 0, 3)
        words += ins(spv.OP_TYPE_POINTER, 6, 12, 2)
        words += ins(spv.OP_VARIABLE, 4, 5, 0)
        words += ins(spv.OP_ACCESS_CHAIN, 4, 10, 5, 11)
        words += ins(spv.OP_IMAGE_TEXEL_POINTER, 6, 7, 5, 8, 9)
        words += ins(spv.OP_IMAGE_TEXEL_POINTER, 6, 12, 10, 8, 9)
        self.assertEqual(census_ns()['image_texel_facts'](struct.pack(f'<{len(words)}I', *words)), ' [texel Rg32ui/32 x2]')
        self.assertEqual(census_ns()['image_texel_facts'](b'not spir-v'), '')


class BindingDiagnosis(unittest.TestCase):
    def test_aggregate_only(self):
        ns = take('vk_android_build.py', ('binding_diagnosis',),
                  {'collections': collections, 'abi': abi, 'spv': spv,
                   'KIND': {abi.KIND_CBUF: 'CBUF', abi.KIND_TEX_UBO: 'TEX_UBO', abi.KIND_TEX_POOL: 'TEX_POOL'}})
        binds = [{'name': 'synthetic-secret-name', 'kind': abi.KIND_CBUF, 'desc': spv.VK_UNIFORM_BUFFER, 'count': 1, 'dim': None, 'reg': 3, 'off': 0x1234}]
        binds += [{'name': f'synthetic-{i}', 'kind': abi.KIND_TEX_UBO, 'desc': spv.VK_COMBINED, 'count': 1,
                   'dim': {'dim': 1, 'array': i == 0, 'ms': False, 'depth': False}, 'reg': i, 'off': 0x40 * i} for i in range(65)]
        binds.append({'name': 'pool', 'kind': abi.KIND_TEX_POOL, 'desc': spv.VK_SAMPLED_IMAGE, 'count': 8192, 'dim': {'dim': 1}})
        text = ns['binding_diagnosis'](binds, {'candidates': 65, 'tried': 4, 'moved': 1, 'refused': collections.Counter({'used-otherwise': 3})}, 64)
        self.assertIn('total=66 overage=2 pool=1', text)
        self.assertIn('kind=CBUF:1,TEX_UBO:65', text)
        self.assertIn('desc=combined:65,uniform-buffer:1', text)
        self.assertIn('dim=1:64,1+array:1,none:1', text)
        self.assertIn('tex_ubo candidates=65 tried=4 moved=1 refused=used-otherwise:3', text)
        self.assertNotIn('synthetic', text); self.assertNotIn('4660', text)

    def test_reflection_keeps_the_image_format(self):
        def ins(op, *words): return [(1 + len(words)) << 16 | op, *words]
        words = [spv.MAGIC, 0x10300, 0, 16, 0]
        words += ins(spv.OP_DECORATE, 5, spv.DEC_BINDING, 0)
        words += ins(spv.OP_TYPE_INT, 2, 64, 0)
        words += ins(spv.OP_TYPE_IMAGE, 3, 2, 1, 0, 0, 0, 2, 40)   # storage image, R64ui
        words += ins(spv.OP_TYPE_POINTER, 4, 0, 3)
        words += ins(spv.OP_VARIABLE, 4, 5, 0)
        r = spv.Module(struct.pack(f'<{len(words)}I', *words)).resources()[0]
        self.assertEqual(r['dim']['format'], 40)
        self.assertEqual(spv.CAPS[5016], 'Int64ImageEXT')


class StorageSlotsDiag(unittest.TestCase):
    def test_cb_fields_kept_for_census_and_slot_decode_unchanged(self):
        ns = take('vk_android_build.py', ('storage_slots',),
                  {'abi': abi, 'SSBO': {'ps': abi.C0_SSBO_PS, 'cs': abi.C0_SSBO_CS},
                   'VK': {'BF_RW': 1, 'BF_NOSLOT': 8}})
        # one decodable (c0 row 2), one whose cb_offset is not a c0 row (the no-slot class), one with no translator record
        binds = [{'kind': abi.KIND_SBUF, 'tbind': 0, 'index': 0, 'reg': None, 'flags': 0},
                 {'kind': abi.KIND_SBUF, 'tbind': 1, 'index': 1, 'reg': None, 'flags': 0},
                 {'kind': abi.KIND_SBUF, 'tbind': 2, 'index': 2, 'reg': None, 'flags': 0}]
        res = {'sbufs': [{'binding': 0, 'cb_slot': 0, 'cb_offset': (abi.C0_SSBO_PS + 2 * abi.C0_ROW) // 4, 'flags': 1},
                         {'binding': 1, 'cb_slot': 0, 'cb_offset': 0x123, 'flags': 0}]}
        ns['storage_slots']('ps', binds, res)
        self.assertEqual((binds[0]['reg'], binds[0]['cb_slot'], binds[0]['sbuf_index']), (2, 0, 0))
        self.assertEqual((binds[1]['reg'], binds[1]['cb_offset']), (None, 0x123))
        self.assertEqual((binds[2]['reg'], binds[2]['cb_slot'], binds[2]['cb_offset']), (None, None, None))


if __name__ == '__main__':
    unittest.main(verbosity=2)
