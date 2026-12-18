#!/usr/bin/env python3
"""[re4-iface-v1] Ampere indexed attributes and derivative masks through the offline translator (arch sm86):
a physical ALD / AST of four components addresses Ra + index * 4 - 0x80, imm11 dropped ([re4-batch2-v1]:
CI35 component 0 correct proved Ra already carries the whole address; adding imm11 shifted every component),
and FSWZADD over a quad shuffle never folds to DPdx / DPdy on Ampere ([re4-batch4-v1]:
the complement masks 0x66 / 0x5a folded by [re4-iface-v1] are the exact negation of the
Maxwell masks through the swizzle-add coefficients, so the fold flipped the sign; the
unfolded shuffle + FSWZADD is what the hardware computes). Synthetic instructions only.
Set DMSH_TEST_XLATE to the offline translator."""
import json, os, struct, subprocess, tempfile, unittest
from pathlib import Path

EXIT = (0x000fea0003800000, 0x000000000000794d)   # hi, lo: EXIT
CTRL = 0x000fe20000000000                          # the control word the other Ampere tests use
PT = 7


def inst(hi, lo):
    return struct.pack('<QQ', lo, hi)


def mov_cbuf(rd):
    return (CTRL | 0xf00, 0x0100000000007a02 | rd << 16)   # MOV Rd, c[4][0] (test_dmsh_ampere_mem MOV_R5)


def ald(rd, ra, addr, count=4):
    lo = 0x321 | PT << 12 | rd << 16 | ra << 24 | 255 << 32 | addr << 40
    hi = CTRL | (count - 1) << 10 | 1 << 13   # count - 1 at bits 74..75, phys at bit 77
    return (hi, lo)


def ast(ra, data, addr, count=4):
    lo = 0x322 | PT << 12 | ra << 24 | data << 32 | addr << 40
    hi = CTRL | (count - 1) << 10 | 1 << 13 | 255 << 0   # vertex RZ at bits 64..71
    return (hi, lo)


def stg(data):
    return (CTRL, 0x986 | PT << 12 | 2 << 24 | data << 32)   # STG [R2.64], Rdata (data is Rb): keeps the value alive


PS_HEADER = struct.pack('<32I', *([0x000c5482] + [0] * 5 + [0xaa] + [0] * 11 + [0xf] + [0] * 13))
IPA_R9 = (CTRL | (0x80 >> 2), 0x000000ff00097326)              # IPA R9, attr 0x80 (test_dmsh_rounding_ipa)
STORE_R6 = (0x000fe8000000c800, 0x0000080609008388)            # STS [R9 * 16 + 8], R6 (test_dmsh_ampere_alu)


def shfl_bfly(rd, ra, lane):
    lo = 0xf89 | PT << 12 | rd << 16 | ra << 24 | 0x1c03 << 40 | lane << 53 | 3 << 58
    return (CTRL | PT << 17, lo)   # predicate destination PT at bits 81..83


def fswzadd(rd, ra, mask, rc):
    lo = 0x822 | PT << 12 | rd << 16 | ra << 24 | mask << 32
    return (CTRL | rc, lo)         # Rc at bits 64..71


def constants(spv):
    w = struct.unpack(f'<{len(spv) // 4}I', spv)
    out, i = set(), 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        if op == 43 and n == 4:   # OpConstant, one word
            out.add(w[i + 3])
        i += n
    return out


def opcodes(spv):
    w = struct.unpack(f'<{len(spv) // 4}I', spv)
    out, i = [], 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        out.append(op)
        i += n
    return out


@unittest.skipUnless(os.environ.get('DMSH_TEST_XLATE'), 'set DMSH_TEST_XLATE to the offline translator')
class IfaceV1(unittest.TestCase):
    def translate(self, code, stage):
        with tempfile.TemporaryDirectory(prefix='iface_v1_') as d:
            work = Path(d)
            (work / 'k.bin').write_bytes(code)
            job = dict(key='k', stage=stage, code=str(work / 'k.bin'), arch='sm86',
                       tex={}, img={}, attr={}, fout={}, debug=True, ssbo_align=64)
            if stage == 'vs':
                job.update(subgroup_size=64, gs_passthrough=False)
            (work / 'jobs.json').write_text(json.dumps([job]))
            r = subprocess.run([os.environ['DMSH_TEST_XLATE'], str(work / 'jobs.json'), d],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((work / 'k.spv').exists(), r.stdout + r.stderr)
            return (work / 'k.spv').read_bytes()

    def test_phys_ald_components_step(self):
        # R10 from a constant buffer (a runtime address), ALD R20..R23, a[R10 + 0x240], phys: [re4-batch2-v1]
        # imm11 (0x240) is dropped, the component offsets are index * 4 - 0x80
        code = bytes(0x80) + inst(*mov_cbuf(10)) + inst(*ald(20, 10, 0x240))
        code += b''.join(inst(*stg(20 + i)) for i in range(4)) + inst(*EXIT)
        consts = constants(self.translate(code, 'vs'))
        for delta in (-0x80, -0x7c, -0x78, -0x74):
            self.assertIn(delta & 0xffffffff, consts)
        self.assertNotIn(0x1c0, consts)

    def test_phys_ast_components_step(self):
        code = bytes(0x80) + inst(*mov_cbuf(10))
        code += b''.join(inst(*mov_cbuf(20 + i)) for i in range(4))
        code += inst(*ast(10, 20, 0x240)) + inst(*EXIT)
        consts = constants(self.translate(code, 'vs'))
        for delta in (-0x80, -0x7c, -0x78, -0x74):
            self.assertIn(delta & 0xffffffff, consts)
        self.assertNotIn(0x1c0, consts)

    def test_ipa_idx_constant_no_w_multiply(self):
        # IPA.IDX R6, a[UR0 + 0x80]: frequency 1 (constant, flat) reads as it is; frequency 0 (pass,
        # perspective) multiplies by w. OpFMul is 133
        for freq, want_mul in ((1, False), (0, True)):
            with self.subTest(freq=freq):
                lo = 0x526 | PT << 12 | 6 << 16 | 0 << 24
                hi = CTRL | (0x80 >> 2) | freq << 14   # addr words at bits 64..71, frequency at 78..79
                code = PS_HEADER + inst(hi, lo) + inst(*stg(6)) + inst(*EXIT)
                self.assertEqual(133 in opcodes(self.translate(code, 'ps')), want_mul)

    def test_fswzadd_ampere_never_folds(self):
        for lane, mask in ((1, 0x66), (2, 0x5a), (1, 0x99), (2, 0xa5)):
            with self.subTest(mask=hex(mask)):
                code = PS_HEADER + inst(*IPA_R9) + inst(*shfl_bfly(1, 9, lane))
                code += inst(*fswzadd(6, 1, mask, 9)) + inst(*stg(6)) + inst(*EXIT)
                ops = opcodes(self.translate(code, 'ps'))
                self.assertNotIn(207, ops)   # OpDPdx
                self.assertNotIn(208, ops)   # OpDPdy


if __name__ == '__main__':
    unittest.main()
