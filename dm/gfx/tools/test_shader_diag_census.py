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
        # [re4-literal-base-v1] recovered storage bases by translator cb_slot: push c[24], a uniform bank c[5], a c0 entry, the raw
        # pool (255), and one cb_slot 1 left no-slot (a literal taken for a base again: the census must name it, never decode it)
        refl = {'key': 'a' * 16, 'stage': 'ps', 'c1': '', 'drv_reads': {'24': {'offsets': [0, 0x500, 0x510], 'dynamic': True}}, 'bindings': [
            {'name': 'fp_s0', 'kind': abi.KIND_SBUF_UBO, 'reg': 21, 'off': 0x500, 'flags': 1, 'desc': 7, 'count': 1, 'cb_slot': 24},
            {'name': 'fp_s4', 'kind': abi.KIND_SBUF_UBO, 'reg': 2, 'off': 16, 'flags': 0, 'desc': 7, 'count': 1, 'cb_slot': 5},
            {'name': 'fp_s5', 'kind': abi.KIND_SBUF, 'reg': 3, 'off': 0, 'flags': 1, 'desc': 7, 'count': 1, 'cb_slot': 0},
            {'name': 'fp_s6', 'kind': abi.KIND_SBUF, 'reg': None, 'off': 0, 'flags': 8, 'desc': 7, 'count': 1,
             'cb_slot': 1, 'cb_offset': 4, 'sbuf_index': 6},
            {'name': 'fp_s1', 'kind': abi.KIND_SBUF, 'reg': None, 'off': 0, 'flags': 8, 'desc': 7, 'count': 1,
             'cb_slot': 0, 'cb_offset': 0x123, 'sbuf_index': 1},
            {'name': 'fp_s3', 'kind': abi.KIND_SBUF, 'reg': None, 'off': 0, 'flags': 9, 'desc': 7, 'count': 1},   # a resumed cache: no cb fields kept
            {'name': 'fp_s2', 'kind': abi.KIND_GMEM_MAP, 'reg': None, 'off': 0, 'flags': 1, 'desc': 7, 'count': 1, 'cb_slot': 255},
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
        self.assertIn('storage base by translator cb_slot (1/2 literal never a base; 255 raw pool): ps cb_slot=24 kind=sbuf_ubo rw=True bindings=1 shaders=1', self.text)
        self.assertIn('ps cb_slot=5 kind=sbuf_ubo rw=False bindings=1 shaders=1', self.text)
        self.assertIn('ps cb_slot=0 kind=sbuf rw=True bindings=1 shaders=1', self.text)
        self.assertIn('ps cb_slot=255 kind=gmem_map rw=True bindings=1 shaders=1', self.text)
        self.assertIn('ps cb_slot=1 kind=sbuf rw=False bindings=1 shaders=1', self.text)   # named, never decoded as a c[1] pair
        self.assertNotIn('reg -2', self.text)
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
        text = ns['binding_diagnosis'](binds, {'candidates': 65, 'tex_ubo': 60, 'tex': 5, 'tried': 4, 'moved': 1, 'refused': collections.Counter({'used-otherwise': 3})}, 64)
        self.assertIn('total=66 overage=2 pool=1', text)
        self.assertIn('kind=CBUF:1,TEX_UBO:65', text)
        self.assertIn('desc=combined:65,uniform-buffer:1', text)
        self.assertIn('dim=1:64,1+array:1,none:1', text)
        self.assertIn('pool candidates=65 tex_ubo=60 tex=5 tried=4 moved=1 refused=used-otherwise:3', text)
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
        # one decodable (c0 row 2), one whose cb_offset is not a c0 row (the no-slot class), one with no translator record,
        # a cb_slot 1 (the c[1] literal segment) and a cb_slot 2 (the c2 driver segment): [re4-literal-base-v1] neither is ever
        # decoded as a base, both stay no-slot; and a uniform bank c[5], decoded as before
        binds = [{'kind': abi.KIND_SBUF, 'tbind': t, 'index': i, 'reg': None, 'flags': 0}
                 for t, i in ((0, 0), (1, 1), (2, 9), (3, 2), (4, 3), (5, 4))]   # index 9: no translator record, and past the fallback's reach
        res = {'sbufs': [{'binding': 0, 'cb_slot': 0, 'cb_offset': (abi.C0_SSBO_PS + 2 * abi.C0_ROW) // 4, 'flags': 1},
                         {'binding': 1, 'cb_slot': 0, 'cb_offset': 0x123, 'flags': 0},
                         {'binding': 3, 'cb_slot': 1, 'cb_offset': 4, 'flags': 1},
                         {'binding': 4, 'cb_slot': 2, 'cb_offset': 0, 'flags': 0},
                         {'binding': 5, 'cb_slot': 5, 'cb_offset': 4, 'flags': 1}]}
        ns['storage_slots']('ps', binds, res)
        self.assertEqual((binds[0]['reg'], binds[0]['cb_slot'], binds[0]['sbuf_index']), (2, 0, 0))
        self.assertEqual((binds[1]['reg'], binds[1]['cb_offset']), (None, 0x123))
        self.assertEqual((binds[2]['reg'], binds[2]['cb_slot'], binds[2]['cb_offset']), (None, None, None))
        self.assertEqual((binds[3]['kind'], binds[3]['reg'], binds[3]['flags']),
                         (abi.KIND_SBUF, None, 1), 'cb_slot 1 is never decoded (no SBUF_UBO reg -2), rw kept')
        self.assertEqual((binds[4]['kind'], binds[4]['reg']), (abi.KIND_SBUF, None), 'cb_slot 2 is not decoded')
        self.assertEqual((binds[5]['kind'], binds[5]['reg'], binds[5]['off'], binds[5]['flags']),
                         (abi.KIND_SBUF_UBO, 2, 16, 1), 'a uniform bank c[5] still decodes')


VK_FLAGS = {'BF_RW': 1, 'BF_ATOMIC': 2, 'BF_FETCH1D': 4, 'BF_NOSLOT': 8, 'BF_SAMP_RAW': 16, 'STAGE_BINDINGS': 64, 'POOL_SAMP_COUNT': 4096}


def plain_tex(**kw):
    e = {'name': 'fp_t2d_cb2_8', 'kind': abi.KIND_TEX, 'desc': spv.VK_COMBINED, 'count': 1, 'reg': 5, 'flags': 0,
         'skind': abi.KIND_SAMP_TEX, 'sreg': 5, 'dim': {'dim': 1, 'array': False, 'ms': False, 'depth': False, 'type': None}}
    e.update(kw)
    if 'dim' in kw: e['dim'] = {**{'dim': 1, 'array': False, 'ms': False, 'depth': False, 'type': None}, **kw['dim']}
    return e


class PlainTexPoolSpec(unittest.TestCase):
    """[re4-tex-pool-v1] plain_tex_pool_spec: a plain texture slot read through the pools from its c2 handle word"""

    def setUp(self):
        self.spec = take('vk_android_build.py', ('plain_tex_pool_spec',),
                         {'re': re, 'abi': abi, 'spv': spv, 'VK': VK_FLAGS})['plain_tex_pool_spec']

    def test_combined_and_separate_slots(self):
        self.assertEqual(self.spec(plain_tex()), {'prefix': 'fp', 'slot': -1, 'off': abi.C2_TEX + 8 * 5, 'samp': None})
        self.assertEqual(self.spec(plain_tex(reg=31, sreg=31))['off'], abi.C2_TEX + 8 * 31)
        sep = plain_tex(reg=128 + 3, skind=abi.KIND_SAMP, sreg=7)
        self.assertEqual(self.spec(sep), {'prefix': 'fp', 'slot': -1, 'off': abi.C2_SEPTEX + 8 * 3,
                                          'samp': (-1, abi.C2_SAMP + 8 * 7)})
        self.assertEqual(self.spec(plain_tex(reg=255, skind=abi.KIND_SAMP_ID, sreg=0x104))['samp'], ('id', 0x104))
        img = plain_tex(desc=spv.VK_SAMPLED_IMAGE, skind=None, sreg=None, reg=130)
        self.assertEqual(self.spec(img), {'prefix': 'fp', 'slot': -1, 'off': abi.C2_SEPTEX + 8 * 2, 'samp': None})

    def test_exclusions(self):
        for why, e in [
                ('slot 32 shares its word with an image slot', plain_tex(reg=32, sreg=32)),
                ('slot 127', plain_tex(reg=127, sreg=127)),
                ('past the separate table', plain_tex(reg=256, skind=abi.KIND_SAMP, sreg=0)),
                ('no slot', plain_tex(reg=None)),
                ('an array', plain_tex(count=2)),
                ('3D', plain_tex(dim={'dim': 2})),
                ('cube', plain_tex(dim={'dim': 3})),
                ('arrayed', plain_tex(dim={'array': True})),
                ('multisampled', plain_tex(dim={'ms': True})),
                ('depth', plain_tex(dim={'depth': True})),
                ('integer', plain_tex(dim={'type': (32, 0)})),
                ('fetch1d', plain_tex(flags=VK_FLAGS['BF_FETCH1D'])),
                ('raw sampler', plain_tex(flags=VK_FLAGS['BF_SAMP_RAW'], skind=abi.KIND_SAMP_UBO, sreg=0)),
                ('sampler in a uniform buffer', plain_tex(skind=abi.KIND_SAMP_UBO, sreg=0)),
                ('no sampler half', plain_tex(skind=None, sreg=None)),
                ('SAMP_TEX of another slot', plain_tex(sreg=6)),
                ('SAMP_TEX of a separate texture', plain_tex(reg=130, sreg=130)),
                ('sampler ID 0', plain_tex(skind=abi.KIND_SAMP_ID, sreg=0)),
                ('sampler ID past the pool', plain_tex(skind=abi.KIND_SAMP_ID, sreg=4096)),
                ('separate sampler past its table', plain_tex(skind=abi.KIND_SAMP, sreg=128)),
                ('a sampled image with a sampler half', plain_tex(desc=spv.VK_SAMPLED_IMAGE)),
                ('not a plain texture', plain_tex(kind=abi.KIND_TEX_UBO)),
                ('a storage image', plain_tex(desc=spv.VK_STORAGE_IMAGE)),
        ]:
            self.assertIsNone(self.spec(e), why)


class PoolTexturesPlain(unittest.TestCase):
    """pool_textures moves plain textures (and still prefers TEX_UBO at the same block cost) with the rewrite stubbed"""

    def run_pool(self, binds):
        moved, specs = set(), {}
        ns = take('vk_android_build.py', ('plain_tex_pool_spec', 'pool_textures'),
                  {'re': re, 'collections': collections, 'abi': abi, 'spv': spv, 'VK': VK_FLAGS})
        def ubo_tables(m, sp, refused=None):
            specs.update(sp); moved.update(sp); return len(sp)
        ns['spv'] = types.SimpleNamespace(VK_COMBINED=spv.VK_COMBINED, VK_SAMPLED_IMAGE=spv.VK_SAMPLED_IMAGE,
                                          DIM_BUFFER=spv.DIM_BUFFER, ubo_handle_tables=ubo_tables)
        ns['classify'] = lambda stage, r, res, m: dict(r, kind=abi.KIND_TEX_POOL) if r['id'] in moved else dict(r)
        ns['storage_slots'] = lambda stage, b, res: None
        ns['ubo_tex_spec'] = lambda name: {'prefix': 'fp', 'slot': 0, 'off': 0, 'samp': None} if 'ubo' in name else None
        m = types.SimpleNamespace(resources=lambda: binds)
        out, n, stats = ns['pool_textures']('ps', [dict(b) for b in binds], {}, m)
        return out, n, stats, specs

    def filler(self, n):
        return [{'name': f'fp_c{i % 14 + 3}', 'kind': abi.KIND_CBUF, 'desc': spv.VK_UNIFORM_BUFFER, 'count': 1,
                 'reg': i % 14, 'flags': 0, 'dim': None, 'id': 1000 + i, 'tbind': i} for i in range(n)]

    def test_plain_textures_move_to_fit(self):
        tex = [dict(plain_tex(reg=r, sreg=r), id=2000 + r, tbind=63 + i) for i, r in enumerate((5, 6, 7))]
        out, n, stats, specs = self.run_pool(self.filler(63) + tex)
        self.assertEqual((n, stats['candidates'], stats['tex'], stats['tex_ubo'], stats['moved']), (2, 3, 3, 0, 2))
        self.assertEqual(sorted(specs), [2006, 2007], 'the last placed move first')
        self.assertEqual(specs[2007], {'prefix': 'fp', 'slot': -1, 'off': abi.C2_TEX + 8 * 7, 'samp': None})
        self.assertEqual(sum(1 for e in out if e['kind'] not in (abi.KIND_TEX_POOL, abi.KIND_SAMP_POOL)), 64)

    def test_tex_ubo_still_first_at_the_same_cost(self):
        binds = self.filler(62) + [{'name': 'fp_c2', 'kind': abi.KIND_DRVCB, 'desc': spv.VK_UNIFORM_BUFFER, 'count': 1,
                                    'reg': 2, 'flags': 0, 'dim': None, 'id': 3000, 'tbind': 62},
                                   dict(plain_tex(), id=2005, tbind=63),
                                   {'name': 'fp_t2d_ubo', 'kind': abi.KIND_TEX_UBO, 'desc': spv.VK_COMBINED, 'count': 1, 'reg': 0,
                                    'flags': 0, 'dim': {'dim': 1}, 'id': 2006, 'tbind': 64}]
        out, n, stats, specs = self.run_pool(binds)
        self.assertEqual((n, sorted(specs)), (1, [2006]), 'both blocks already read: the TEX_UBO moves, as before')
        self.assertEqual((stats['tex'], stats['tex_ubo']), (1, 1))


class LiteralBaseSource(unittest.TestCase):
    """[re4-literal-base-v1] source guard (no dotnet in this test): the translator never takes c[1]/c[2] for a storage base, the
    other operand wins in either order with the Add chain recursed, and no reg -2 c[1]-pair reading remains in the build or host"""

    def read(self, rel):
        with open(os.path.join(HERE, rel)) as f: return f.read()

    def test_translator_literal_guard(self):
        gts = self.read('../../third_party/ryujinx/src/Ryujinx.Graphics.Shader/Translation/Optimizations/GlobalToStorage.cs')
        self.assertIn('IsLiteralCb(int slot) => slot == 1 || slot == 2', gts)
        self.assertIn('!IsLiteralCb(baseAddress.GetCbufSlot())', gts, 'GetBaseAddressCbWithOffset refuses a literal bank')
        self.assertIn('if (literal1 && literal2)', gts)
        self.assertIn('return SearchResult.NotFound;', gts[gts.index('if (literal1 && literal2)'):][:200],
                      'two literal operands trace to no buffer (raw pool), never a literal pair')
        self.assertIn('otherBase.Type == OperandType.ConstantBuffer', gts, 'the other constant buffer wins in either order')
        self.assertGreaterEqual(gts.count('FindUniqueBaseAddressCb(gtsContext, block,'), 4,
                                'the Add chain is recursed into (literal side, chain address base, neither side)')
        self.assertIn('WithAddedOffset(literalSrc)', gts, 'the literal rides as an offset of the recovered base')
        self.assertIn('depth > 8', gts, 'the recursion is bounded')

    def test_no_reg_minus2_reading(self):
        build = self.read('vk_android_build.py')
        self.assertNotIn('C1_SBUF_UBO_REG', build)
        self.assertNotIn("cb_slot'] == 1", build, 'cb_slot 1 is never decoded in storage_slots')
        self.assertIn('storage base by translator cb_slot', build, 'the census aggregates the recovered base')
        for rel in ('../vk_android/vka_bind.c', '../vk_android/vka_bind.h', '../vk_android/vka_exec.c'):
            src = self.read(rel)
            self.assertNotIn('VKA_C1_SBUF_UBO_REG', src, rel)
            self.assertNotIn('re4-c1-storage-v1', src, rel)
        delta = self.read('vk_android_delta.py')
        self.assertIn("VK['KIND_SBUF_UBO'] and struct.unpack_from('<h',b,8)[0]==-2", delta,
                      'a repair selects an older library\'s reg -2 entries')


if __name__ == '__main__':
    unittest.main(verbosity=2)
