#!/usr/bin/env python3
# The Android shader library's delta update (android/SHADERS.md#delta-updates): after a tools change (a new DMSH_VK_CHAIN), a phone keeps every shader whose library entry is
# the same in the new version and translates only the rest. Three parts, all in this importable module (vk_android_build.py is a script; the tests and the app's checks use this):
#   - the entry hash: one shader's library entry as the library stores it (the 64-byte entry with its positions in the file zeroed, its binding records, its c1 bytes, and each
#     module's variant, SPIR-V size and SPIR-V words), without the header's version fields and without the modules' codec or stored bytes, so a zstd of another version
#     (the phone's) gives the same hash;
#   - the manifest (dm/games/<id>/vk_delta.tsv, in the APK's tools): a full Mac build's hash of every shader key the phone builds (the profile's map, or for a profile with
#     a selected set, shader_seen.tsv, that set and its paired pixel shaders: phone_keys), hashes only (no game bytes), checked by manifest_problems before it goes into
#     the profile;
#   - the ABI digest (DMSH_VK_ABI): what the replay reads of a library and its modules (dmsh_abi_vk.h and dmsh_abi.h without comments). A library whose header carries
#     the host's ABI digest can be played while its update runs, whatever its versions (vka_shlib_check).
# This file is one of DMSH_VK_CHAIN's files (vk_android_build.py VK_FILES): it decides which old entries a build reuses.
import concurrent.futures as cf, hashlib, mmap, os, re, struct

HERE = os.path.dirname(os.path.abspath(__file__)); GFX = os.path.dirname(HERE)
ABI_VK = os.path.join(GFX, 'nvn', 'dmsh_abi_vk.h'); ABI = os.path.join(GFX, 'nvn', 'dmsh_abi.h')
_DEFINE = re.compile(r'#define DMSH_VK_([A-Z][A-Z0-9_]*)[ \t]+(0x[0-9A-Fa-f]+|[1-9][0-9]*|0|"[^"\\]*")(?:[ \t]+//.*)?')


def vk_values(path=ABI_VK):
    """{name without DMSH_VK_: int or str} of dmsh_abi_vk.h's #define lines (its structs are for C)"""
    out = {}
    with open(path) as f: lines = f.read().splitlines()
    for line in lines:
        s = line.strip()
        if not s.startswith('#define DMSH_VK_'): continue
        m = _DEFINE.fullmatch(s)
        if not m: raise ValueError(f'{path}: not a definition this tool can read: {s}')
        out[m.group(1)] = m.group(2)[1:-1] if m.group(2).startswith('"') else int(m.group(2), 0)
    return out


VK = vk_values()
HEAD = struct.Struct('<II16s16s16s16sIIIIIIQQHH12s')   # dmsh_vk_header; the last 12 bytes: abi (DMSH_VK_ABI, 12 characters, no NUL; zero in a library made before it)
ENTRY = struct.Struct('<QQBBHIIHH3HBBIIII8x')           # dmsh_vk_entry; the last 8 bytes: c1_off_hi (a position, below) and first_store_count
MOD = struct.Struct('<IIIBBH')                            # dmsh_vk_module; the last field: off_hi, bits 32-47 of the offset
POS = (20, 24, 44, 56)   # the entry's positions in its file: first module, first binding, c1 offset and its high 32 bits (zeroed in the hash and in a reused entry, set again by write_library)


def mod_off(off, off_hi): return off_hi << 32 | off   # a module record's offset in the blob (dmsh_abi_vk.h: off_hi is 0 unless the blob passes 4 GiB)
def c1_off(entry): return struct.unpack_from('<I', entry, 56)[0] << 32 | struct.unpack_from('<I', entry, 44)[0]   # an entry's c1 offset in the blob
assert HEAD.size == VK['HEADER_SIZE'] and ENTRY.size == VK['ENTRY_SIZE'] and MOD.size == VK['MOD_SIZE']
HASH_LEN = 16   # hex digits of an entry hash in the manifest: 64 bits, against at most tens of thousands of entries a game
SPLIT_BLOB = 1 << 63   # runtime layer only: blob_off encodes the companion blob's generation
RESULT_ID_SIZE = 16


def blob_path(path, generation):
    return f'{path}.blob-{generation:016x}'


def field(b): return bytes(b).rstrip(b'\0').decode('ascii', 'replace')


def abi_digest(paths=(ABI_VK, ABI)):
    """DMSH_VK_ABI: the hash of what the replay reads of a library and of the modules in it, the two ABI headers with their comments and blank space taken out (a comment
    or a reflowed line does not change it; a number, a struct field or DMSH_VK_ABI_REV does). 12 hex digits, the library header's abi field"""
    h = hashlib.sha256(b'dmsh_vk_abi\0')
    for p in paths:
        with open(p) as f: t = re.sub(r'/\*.*?\*/', ' ', f.read(), flags=re.S)
        t = re.sub(r'//[^\n]*', '', t)
        h.update(os.path.basename(p).encode() + b'\0' + ' '.join(t.split()).encode() + b'\0')
    return h.hexdigest()[:12]


def zeroed(entry):
    """An entry's 64 bytes with its positions in the file zeroed"""
    e = bytearray(entry)
    for o in POS: struct.pack_into('<I', e, o, 0)
    return bytes(e)


def entry_hash(entry, binds, c1, modules):
    """One shader's library entry → its manifest hash. entry: the 64 bytes (positions zeroed here), binds: its binding records, c1: its c1 bytes, modules: [(variant, SPIR-V)]
    in the library's order"""
    h = hashlib.sha256(b'DMVKENT1')
    h.update(zeroed(entry)); h.update(struct.pack('<I', len(binds))); h.update(binds); h.update(struct.pack('<I', len(c1))); h.update(c1)
    for variant, spirv in modules: h.update(struct.pack('<II', variant, len(spirv))); h.update(spirv)
    return h.hexdigest()[:HASH_LEN]


def spirv(stored, codec, zstd):
    if codec == VK['CODEC_ZSTD']:
        if zstd is None: raise ValueError('a zstd module and no zstd in this Python')
        try: return zstd.decompress(bytes(stored))
        except Exception as e: raise ValueError(f'zstd: {e}') from e   # a damaged frame (ZstdError is no ValueError): the entry is not reused
    if codec != VK['CODEC_RAW']: raise ValueError(f'codec {codec}')
    return bytes(stored)


class Library:
    """A dmsh_vk.lib read as the replay reads it (mapped; every range checked when an entry is taken). .version, .chain, .game, .inputs, .abi from the header; .index
    {key: entry number}; entry(i) → (key, entry bytes, binding records, c1 bytes, [(variant, size, stored bytes, codec)])"""
    def __init__(self, path):
        self.path = path
        for attempt in range(3):
            with open(path, 'rb') as f:
                opened = os.fstat(f.fileno())
                self.size = opened.st_size
                if self.size < HEAD.size: raise ValueError(f'{path}: shorter than the header')
                self.m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            self.payload = self.m
            self.payload_path = path   # [re4-fast-repair-v1] where module bytes live, for lazy Stored reads
            try:
                self._read_header()
                return
            except FileNotFoundError:
                self.close()
                if attempt == 2 or os.path.samestat(opened, os.stat(path)): raise
            except BaseException:
                self.close()
                raise

    def _read_header(self):
        path = self.path
        (magic, version, chain, vkc, game, inputs, self.ne, self.eo, self.nb, self.bo, self.nm, self.mo, self.blob_off, self.blob_size, self.sg, self.sa,
         abi) = HEAD.unpack_from(self.m, 0)
        if magic != VK['LIB_MAGIC'] or version != VK['LIB_VERSION']: raise ValueError(f'{path}: magic {magic:#x} version {version}, not a library this tool reads')
        mod_end = self.mo + self.nm * MOD.size
        if self.eo + self.ne * ENTRY.size > self.size or self.bo + self.nb * VK['BIND_SIZE'] > self.size or mod_end > self.size:
            raise ValueError(f'{path}: a table out of the file')
        self.generation = self.blob_off & (SPLIT_BLOB - 1) if self.blob_off & SPLIT_BLOB else 0
        if self.blob_off & SPLIT_BLOB:
            self.result_ids = (mod_end + 15) & ~15
            if not self.generation or self.result_ids + self.ne * RESULT_ID_SIZE != self.size:
                raise ValueError(f'{path}: invalid layer index')
            self.blob_off = 0
            with open(blob_path(path, self.generation), 'rb') as f:
                if self.blob_size > os.fstat(f.fileno()).st_size: raise ValueError(f'{path}: layer payload is cut short')
                self.payload = mmap.mmap(f.fileno(), self.blob_size, access=mmap.ACCESS_READ) if self.blob_size else b''
                self.payload_path = blob_path(path, self.generation)
        elif self.blob_off + self.blob_size > self.size:
            raise ValueError(f'{path}: blob out of the file')
        self.chain, self.version, self.game, self.inputs = field(chain), field(vkc), field(game), field(inputs)
        self.abi = field(abi) if abi.strip(b'\0') and all(48 <= c < 58 or 97 <= c < 103 for c in abi) else ''
        self.index = {f'{struct.unpack_from("<Q", self.m, self.eo + ENTRY.size * i)[0]:016x}': i for i in range(self.ne)}

    def entry(self, i):
        o = self.eo + ENTRY.size * i
        e = bytes(self.m[o:o + ENTRY.size])
        key, _, _, mc, _, m0, b0, bc = struct.unpack_from('<QQBBHIIH', e)
        c1o, c1_len = c1_off(e), struct.unpack_from('<I', e, 48)[0]
        if m0 + mc > self.nm or b0 + bc > self.nb or c1o + c1_len > self.blob_size: raise ValueError(f'{self.path}: entry {key:016x} out of range')
        binds = bytes(self.m[self.bo + VK['BIND_SIZE'] * b0:self.bo + VK['BIND_SIZE'] * (b0 + bc)])
        c1 = bytes(self.payload[self.blob_off + c1o:self.blob_off + c1o + c1_len])
        mods = []
        for j in range(m0, m0 + mc):
            off, size, stored, variant, codec, off_hi = MOD.unpack_from(self.m, self.mo + MOD.size * j)
            off = mod_off(off, off_hi)
            if off + stored > self.blob_size: raise ValueError(f'{self.path}: entry {key:016x}: a module out of the blob')
            mods.append((variant, size, self.payload[self.blob_off + off:self.blob_off + off + stored], codec))
        return f'{key:016x}', e, binds, c1, mods

    def entry_lazy(self, i):
        """entry() with module bytes left in the library file: mods are (variant, size, absolute offset in payload_path, stored length, codec).
        [re4-fast-repair-v1] A repair reuses ~42k entries: copying every module out, writing 42k result files, syncing and reading them
        back was minutes of a repair that changed 5 shaders. The library writer streams each module from the base file instead."""
        o = self.eo + ENTRY.size * i
        e = bytes(self.m[o:o + ENTRY.size])
        key, _, _, mc, _, m0, b0, bc = struct.unpack_from('<QQBBHIIH', e)
        c1o, c1_len = c1_off(e), struct.unpack_from('<I', e, 48)[0]
        if m0 + mc > self.nm or b0 + bc > self.nb or c1o + c1_len > self.blob_size: raise ValueError(f'{self.path}: entry {key:016x} out of range')
        binds = bytes(self.m[self.bo + VK['BIND_SIZE'] * b0:self.bo + VK['BIND_SIZE'] * (b0 + bc)])
        c1 = bytes(self.payload[self.blob_off + c1o:self.blob_off + c1o + c1_len])
        mods = []
        for j in range(m0, m0 + mc):
            off, size, stored, variant, codec, off_hi = MOD.unpack_from(self.m, self.mo + MOD.size * j)
            off = mod_off(off, off_hi)
            if off + stored > self.blob_size: raise ValueError(f'{self.path}: entry {key:016x}: a module out of the blob')
            mods.append((variant, size, self.blob_off + off, stored, codec))
        return f'{key:016x}', e, binds, c1, mods

    def hash_of(self, i, zstd):
        """(key, entry hash, the entry as entry() gives it)"""
        k, e, b, c1, mods = self.entry(i)
        sp = [(v, spirv(st, codec, zstd)) for v, size, st, codec in mods]
        for (v, size, _, _), (_, s) in zip(mods, sp):
            if len(s) != size: raise ValueError(f'{self.path}: entry {k}: module {v} is {len(s)} bytes, its record says {size}')
        return k, entry_hash(e, b, c1, sp), (k, e, b, c1, mods)

    def result_offsets(self, key, result_id):
        """Positions of a published result without reading its payload."""
        i = self.index.get(key)
        if not self.generation or i is None or not any(result_id): return None
        at = self.result_ids + i * RESULT_ID_SIZE
        if self.m[at:at + RESULT_ID_SIZE] != result_id: return None
        at = self.eo + i * ENTRY.size
        e = self.m[at:at + ENTRY.size]
        m0 = struct.unpack_from('<I', e, 20)[0]
        if m0 + e[17] > self.nm: raise ValueError(f'{self.path}: invalid layer module table')
        offsets = []
        for j in range(m0, m0 + e[17]):
            off, _, stored, _, _, hi = MOD.unpack_from(self.m, self.mo + j * MOD.size)
            pos = mod_off(off, hi)
            if pos + stored > self.blob_size: raise ValueError(f'{self.path}: invalid layer module')
            offsets.append(pos)
        c1 = c1_off(e)
        if c1 + struct.unpack_from('<I', e, 48)[0] > self.blob_size: raise ValueError(f'{self.path}: invalid layer constants')
        return c1, offsets

    def noslot_keys(self):
        """Keys whose entry holds a kind-SBUF BF_NOSLOT binding [re4-storage-v1], a kind-SBUF_UBO reg -2 binding, or a kind-IMG
        BF_NOSLOT binding [re4-imgpush-v2]: the slot decode failed at translation, or the entry is an older library's c[1]-pair storage
        ([re4-literal-base-v1]: c[1] is a literal segment, never a base, and the host no longer reads a reg -2 pair), or its image handle
        sits in the pushed constants c[24] and the older decode left it no-slot (the CI32 census: 21 such bindings in 8 compute shaders,
        cp_i_cb24_*; the current decode records them IMG_UBO reg 21), so a repair must retranslate them (and print the census) instead of
        reusing them byte for byte forever. The bind record's reg is the int16 at byte 8 (dmsh_abi_vk.h dmsh_vk_bind)"""
        out=set()
        for i in range(self.ne):
            o=self.eo+ENTRY.size*i
            key,b0,bc=struct.unpack_from('<Q',self.m,o)[0],struct.unpack_from('<I',self.m,o+24)[0],struct.unpack_from('<H',self.m,o+28)[0]
            if b0+bc>self.nb: raise ValueError(f'{self.path}: entry {key:016x} out of range')
            for j in range(b0,b0+bc):
                b=self.m[self.bo+VK['BIND_SIZE']*j:self.bo+VK['BIND_SIZE']*(j+1)]
                if (b[0] in (VK['KIND_SBUF'], VK['KIND_IMG']) and b[5]&VK['BF_NOSLOT']) or \
                        (b[0]==VK['KIND_SBUF_UBO'] and struct.unpack_from('<h',b,8)[0]==-2): out.add(f'{key:016x}'); break
        return out

    def batch4_keys(self, zstd, progress=None, want=None):
        """[re4-batch4-v1] Repair classes in the base library for the batch4 repair: 'vec4_32' unsplit exact
        indexed IO in a stage the split runs on (vertex/geometry/pixel; a mesh array is per-vertex and never
        splits, so selecting it would only waste the quarter), 'deriv' a pixel shader whose base module
        carries OpDPdx/OpDPdy (207/208: the folded Ampere derivative, sign-flipped against the unfolded
        shuffle + FSWZADD; Optimizer.cs no longer folds Ampere), plus the batch2 classes for the census
        line. The build selects vec4_32 whole and deriv up to the quarter budget (deriv_tranche)."""
        if want is not None and not want:   # [re4-fast-repair-v1] only changed: every class already applied in this base, no scan at all
            return {'vec4_32': set(), 'split': set(), 'nonvec': set(), 'alpha_half': set(), 'deriv': set()}
        out = self.batch2_keys(zstd, progress=progress)
        stage = {}
        for i in range(self.ne):
            o = self.eo + ENTRY.size * i
            stage[f"{struct.unpack_from('<Q', self.m, o)[0]:016x}"] = self.m[o + 16]
        out['vec4_32'] = {k for k in out['vec4_32'] if stage.get(k) in (VK['STAGE_VS'], VK['STAGE_GS'], VK['STAGE_FS'])}
        out['deriv'] = {k for k in out.get('deriv', set()) if stage.get(k) == VK['STAGE_FS']}
        return out

    def batch2_keys(self, zstd, progress=None):
        """[re4-batch2-v1] Repair classes in the base library, by signature: 'vec4_32' unsplit indexed IO,
        'split' dm_io variables from the previous split (their phys ALD/AST delta and split shape change),
        'nonvec' located array IO that is not the exact f32 vec4[32]@0, 'alpha_half' a half vec4 colour 0
        with no dm_alpha_func test yet. Derivative/IPA classes ride the split/vec4_32 signatures (their
        indexed form is the same array IO); a module already carrying the alpha test is not reselected.
        [re4-batch3-v1] Scanned in parallel with progress: serially decompressing every VS/GS/PS/MS base
        module took minutes with no line out, so the card stood at the shader step's start (CI47, 18%)."""
        out = {'vec4_32': set(), 'split': set(), 'nonvec': set(), 'alpha_half': set(), 'deriv': set()}   # [re4-batch4-v1] deriv
        idx = [i for i in range(self.ne)
               if self.m[self.eo + ENTRY.size * i + 16] in (VK['STAGE_VS'], VK['STAGE_GS'], VK['STAGE_FS'], VK['STAGE_MS'])]
        def scan(i):
            key, _e, _b, _c1, mods = self.entry(i)
            for variant, size, stored, codec in mods:
                if variant != VK['MOD_BASE']: continue
                try: data = spirv(stored, codec, zstd)
                except Exception: break
                return key, spv_batch2_classes(data) if len(data) == size else set()
            return key, set()
        with cf.ThreadPoolExecutor(max(1, min(16, os.cpu_count() or 8))) as ex:   # [re4-fast-repair-v1] every core scans
            for n, (key, classes) in enumerate(ex.map(scan, idx), 1):
                for cls in classes: out[cls].add(key)
                if progress and (n % 2048 == 0 or n == len(idx)): progress(n, len(idx))
        return out

    def iface_keys(self, zstd):
        """[re4-iface-v1] Keys whose base module declares a vec4[32] array Input or Output (the indexed attributes:
        a physical ALD / AST, whose components the translator read and wrote at one element before the
        imm11 + index * 4 fix and the per-location split), in the stages that have them (vertex, geometry,
        pixel, mesh; tessellation arrays are per-vertex/control-point and are not split, so those entries are
        not scanned). A repair retranslates these instead
        of reusing the wrong components byte for byte. Modules that cannot be read are left to the reuse path's
        own error, not silently selected or dropped here"""
        out = set()
        for i in range(self.ne):
            o = self.eo + ENTRY.size * i
            if self.m[o + 16] not in (VK['STAGE_VS'], VK['STAGE_GS'], VK['STAGE_FS'], VK['STAGE_MS']): continue
            key, _e, _b, _c1, mods = self.entry(i)
            for variant, size, stored, codec in mods:
                if variant != VK['MOD_BASE']: continue
                try: data = spirv(stored, codec, zstd)
                except Exception: break
                if len(data) == size and spv_batch2_classes(data): out.add(key)   # [re4-batch2-v1] incl. already-split dm_io
                break
        return out

    def close(self):
        if self.payload is not self.m and isinstance(self.payload, mmap.mmap): self.payload.close()
        self.m.close()


def spv_vec4_32_io(data):
    """[re4-iface-v1] Whether a SPIR-V module declares an Input or Output variable of type vec4[32] (float):
    the indexed-attribute array. Pure, on the module's words alone"""
    if len(data) % 4 or len(data) < 20: return False
    w = struct.unpack(f'<{len(data) // 4}I', data)
    if w[0] != 0x07230203: return False
    types, consts, vars_, loc = {}, {}, {}, set()
    i = 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        if not n or i + n > len(w): return False
        x = w[i:i + n]
        if 19 <= op <= 39 and n >= 2: types[x[1]] = x
        elif op == 43 and n >= 4: consts[x[2]] = x[3]          # OpConstant
        elif op == 59 and n >= 4: vars_[x[2]] = (x[1], x[3])   # OpVariable: pointer type, storage class
        elif op == 71 and n >= 4 and x[2] == 30: loc.add(x[1])  # OpDecorate Location
        i += n
    for vid, (ptr, sc) in vars_.items():
        if sc not in (1, 3) or vid not in loc: continue        # Input / Output, located
        p = types.get(ptr)
        if not p or p[0] & 0xffff != 32 or len(p) < 4: continue
        arr = types.get(p[3])
        if not arr or arr[0] & 0xffff != 28 or len(arr) < 4 or consts.get(arr[3]) != 32: continue
        vec = types.get(arr[2])
        if not vec or vec[0] & 0xffff != 23 or len(vec) < 4 or vec[3] != 4: continue
        flt = types.get(vec[2])
        if flt and flt[0] & 0xffff == 22 and len(flt) >= 3 and flt[2] == 32: return True
    return False


def spv_batch2_classes(data):
    """[re4-batch2-v1] Which repair classes a base module's SPIR-V shows (see Library.batch2_keys). Pure."""
    if len(data) % 4 or len(data) < 20: return set()
    w = struct.unpack(f'<{len(data) // 4}I', data)
    if w[0] != 0x07230203: return set()
    types, consts, vars_, loc, names = {}, {}, {}, {}, {}
    i = 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        if not n or i + n > len(w): return set()
        x = w[i:i + n]
        if 19 <= op <= 39 and n >= 2: types[x[1]] = x
        elif op == 43 and n >= 4: consts[x[2]] = x[3]
        elif op == 59 and n >= 4: vars_[x[2]] = (x[1], x[3])
        elif op == 71 and n >= 4 and x[2] == 30: loc[x[1]] = x[3]
        elif op == 5 and n >= 3:   # OpName
            raw = b''.join(struct.pack('<I', v) for v in x[2:]).split(b'\0')[0]
            names[x[1]] = raw.decode('utf-8', 'replace')
        i += n
    out = set()
    if any(re.fullmatch(r'dm_io\d+', nm) for nm in names.values()): out.add('split')
    i = 5
    while i < len(w):   # [re4-batch4-v1] a folded derivative (OpDPdx 207 / OpDPdy 208) anywhere in the module
        n, op = w[i] >> 16, w[i] & 0xffff
        if not n or i + n > len(w): break
        if op in (207, 208): out.add('deriv'); break
        i += n
    for vid, (ptr, sc) in vars_.items():
        if sc not in (1, 3) or vid not in loc: continue
        p = types.get(ptr)
        if not p or p[0] & 0xffff != 32 or len(p) < 4: continue
        t = types.get(p[3])
        if not t: continue
        if sc == 3 and loc[vid] == 0 and t[0] & 0xffff == 23 and len(t) >= 4 and t[3] == 4:
            flt = types.get(t[2])
            if flt and flt[0] & 0xffff == 22 and len(flt) >= 3 and flt[2] == 16 and 'dm_alpha_func' not in names.values():
                out.add('alpha_half')
        if t[0] & 0xffff != 28 or len(t) < 4: continue   # not an array
        vec = types.get(t[2]); exact = False
        if vec and vec[0] & 0xffff == 23 and len(vec) >= 4 and vec[3] == 4 and consts.get(t[3]) == 32 and loc[vid] == 0:
            flt = types.get(vec[2])
            exact = bool(flt and flt[0] & 0xffff == 22 and len(flt) >= 3 and flt[2] == 32)
        out.add('vec4_32' if exact else 'nonvec')
    return out


def library_hashes(path, zstd, nj=8):
    """(Library, {key: entry hash}) of every entry of a library file"""
    L = Library(path)
    with cf.ThreadPoolExecutor(nj) as ex: out = {k: h for k, h, _ in ex.map(lambda i: L.hash_of(i, zstd), range(L.ne))}   # zstd and hashlib drop the GIL
    return L, out


# ---- the manifest: dm/games/<id>/vk_delta.tsv
MANIFEST = 'vk_delta.tsv'
_HEAD_TEXT = ('# The Android shader library delta manifest (dm/gfx/tools/vk_android_delta.py, android/SHADERS.md#delta-updates): the hash of every shader\'s library entry in\n'
              '# the version below, from a full Mac build; "-" for a shader that did not build. Hashes only. "from" rows: shaders a phone with that older library translates\n')
_ROW = {'version': re.compile(r'[0-9a-f]{12}'), 'game': re.compile(r'[0-9A-F]{16}'), 'inputs': re.compile(r'[0-9a-f]{12}')}
_KEY_ROW = re.compile(r'([0-9a-f]{16})\t([0-9a-f]{%d}|-)' % HASH_LEN)
_FROM_ROW = re.compile(r'from\t([0-9a-f]{12})\t(\d+)')
# "stamp" rows: an older library that is this version's byte for byte but for the header's version and abi fields (STAMP_FIELDS), by the SHA-256 of the whole older file
# and of the whole file this version's build wrote. A phone with that older library writes this version's by rewriting those fields (ShaderLibs.restamp: no shader
# translated, no split) and takes it only when the result's SHA-256 is the second one. A later version whose shaders change has no such row: phones update as before
_STAMP_ROW = re.compile(r'stamp\t([0-9a-f]{12})\t([0-9a-f]{64})\t([0-9a-f]{64})')
STAMP_FIELDS = ((24, 16), (116, 12))   # dmsh_vk_header: vk_chain (the library's version, NUL padded), abi (12 hex digits; zero before the field existed)


def stamp_only(old, new, chunk=1 << 22):
    """Whether two library files differ only inside STAMP_FIELDS (same size, every other byte equal)"""
    if os.path.getsize(old) != os.path.getsize(new): return False
    with open(old, 'rb') as a, open(new, 'rb') as b:
        ha, hb = bytearray(a.read(128)), bytearray(b.read(128))
        for off, n in STAMP_FIELDS: ha[off:off + n] = hb[off:off + n] = bytes(n)
        if ha != hb: return False
        while True:
            x, y = a.read(chunk), b.read(chunk)
            if x != y: return False
            if not x: return True


def restamped_header(head, version, abi):
    """The first 128 bytes of a library with its version and abi fields set, as ShaderLibs.restamp writes them"""
    h = bytearray(head[:128])
    (vo, vn), (ao, an) = STAMP_FIELDS
    h[vo:vo + vn] = version.encode('ascii').ljust(vn, b'\0')
    h[ao:ao + an] = abi.encode('ascii').ljust(an, b'\0')
    return bytes(h)


def sha256_file(path, chunk=1 << 22):
    d = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(chunk), b''): d.update(b)
    return d.hexdigest()


def format_manifest(version, game, inputs, hashes, froms=(), stamps=()):
    """The manifest's text: hashes {key: hash or '-'}, froms [(older version, shaders to translate from it)], stamps [(older version, its file's SHA-256, this
    version's file's SHA-256)]"""
    out = [_HEAD_TEXT, f'version\t{version}\n', f'game\t{game}\n', f'inputs\t{inputs}\n']
    out += [f'from\t{v}\t{n}\n' for v, n in sorted(froms)]
    out += [f'stamp\t{v}\t{o}\t{n}\n' for v, o, n in sorted(stamps)]
    out += [f'{k}\t{hashes[k]}\n' for k in sorted(hashes)]
    text = ''.join(out)
    bad = manifest_problems(text)
    if bad: raise ValueError('manifest: ' + '; '.join(bad[:3]))
    return text


def manifest_problems(text):
    """The leak check before a manifest goes into a profile (and the APK): every line is the comment above, a version / game / inputs / from row or a key and a hash, all
    hex in fixed widths, so no path, name or other text can ride along. → [problems]"""
    bad, seen = [], set()
    lines = text.split('\n')
    if lines and lines[-1] == '': lines.pop()
    head = _HEAD_TEXT.rstrip('\n').split('\n')
    if lines[:len(head)] != head: bad.append('the comment at the top is not the one format_manifest writes')
    for n, l in enumerate(lines[len(head):], len(head) + 1):
        c = l.split('\t')
        if c[0] in _ROW:
            if len(c) != 2 or not _ROW[c[0]].fullmatch(c[1]): bad.append(f'line {n}: a {c[0]} row that is not one value of its form')
            elif c[0] in seen: bad.append(f'line {n}: {c[0]} twice')
            seen.add(c[0])
        elif not (_KEY_ROW.fullmatch(l) or _FROM_ROW.fullmatch(l) or _STAMP_ROW.fullmatch(l)): bad.append(f'line {n}: not a key and a hash ({len(l)} characters)')
    for r in _ROW:
        if r not in seen: bad.append(f'no {r} row')
    return bad


def parse_manifest(text):
    """→ {'version', 'game', 'inputs', 'from': {version: count}, 'stamp': {version: (old SHA-256, new SHA-256)}, 'hashes': {key: hash or '-'}}; ValueError when
    manifest_problems finds any"""
    bad = manifest_problems(text)
    if bad: raise ValueError('; '.join(bad[:3]))
    out = {'from': {}, 'stamp': {}, 'hashes': {}}
    for l in text.split('\n'):
        c = l.split('\t')
        if c[0] in _ROW: out[c[0]] = c[1]
        elif c[0] == 'from': out['from'][c[1]] = int(c[2])
        elif c[0] == 'stamp' and len(c) == 4: out['stamp'][c[1]] = (c[2], c[3])
        elif len(c) == 2 and _KEY_ROW.fullmatch(l): out['hashes'][c[0]] = c[1]
    return out


SELECTED = 'shader_seen.tsv'   # a profile's selected set (android/SHADERS.md "Selected shaders"): rows "key<TAB>stage"


def selection(seen_text, map_keys):
    """The keys of a profile's selected set (SELECTED's text) that its shader map has, sorted, each once: what the phone passes (ShaderLibs.selection) and the Mac's
    selected build takes"""
    return sorted({l[:16] for l in seen_text.split('\n') if re.match(r'[0-9a-f]{16}', l)} & set(map_keys))


def phone_keys(map_keys, seen_text, pairs, build_keys):
    """The keys a phone's shaders step builds, which a published manifest must hold exactly: every key of the map, or with a selected set (seen_text, None without one)
    its keys with the pixel shaders paired with them (build_keys: dmsh_build.py's, as vk_android_build.py takes it). → set; ValueError for a set that names no key of the map
    (the phone refuses that step)"""
    if seen_text is None: return set(map_keys)
    sel = selection(seen_text, map_keys)
    if not sel: raise ValueError(f'the profile\'s {SELECTED} names none of the shaders of its shader_map.tsv')
    return set(build_keys(sel, set(map_keys), pairs))


# a one-version split of a multi-version profile can lack a paired pixel shader.
def package_keys(want, locations, pairs, absent, build_keys):
    """Expand the selection using only the dependencies allowed for this package."""
    if not absent:
        return build_keys(want, locations, pairs)
    available = locations.keys() - absent
    selected = want - absent
    if not available or (want and not selected):
        raise ValueError("the shader selection is empty after excluding the validated missing shaders")
    return build_keys(selected, available, pairs)


def coverage(manifest, keys):
    """(the keys of a build that the manifest has, those it lacks), in the build's order. A manifest serves the keys it has whatever else it or the build holds: an entry is
    the key's alone once the tools (the version) and the profile's inputs are fixed, so a manifest of another key set (the profile's selection as published against a build
    of other keys, or a selection changed since) reuses and checks only the keys both have. The others are translated and not checked"""
    h = manifest['hashes'] if manifest else {}
    return [k for k in keys if k in h], [k for k in keys if k not in h]


def reuse_candidates(manifest, keys, done):
    """The keys of a build that a delta may take from an older library: those without a result yet (done) that the manifest has as built (a hash, not "-"). A key the
    manifest lacks (a key list of another selection) is translated"""
    h = manifest['hashes'] if manifest else {}
    return [k for k in keys if k not in done and h.get(k, '-') != '-']


def find_entry(manifest, key, libs, zstd):
    """The entry of the newest library (libs: Library objects, newest first) whose entry for key has the manifest's hash → (Library, the entry as Library.entry gives it,
    [why an entry could not be read]); (None, None, [...]) when none has it. An entry that cannot be read (damaged zstd, out of range) is passed over"""
    errs = []
    for L in libs:
        i = L.index.get(key)
        if i is None: continue
        try: _, h, ent = L.hash_of(i, zstd)
        except Exception as ex: errs.append(f'{L.version}: {type(ex).__name__}: {ex}'); continue
        if h == manifest['hashes'][key]: return L, ent, errs
    return None, None, errs


def check(manifest, keys, hashes):
    """The end of a build with a manifest: (the keys checked: the build's that the manifest has, the build's keys it lacks (not checked), [(key, the manifest's hash,
    the library's or None)] of the checked keys whose entry is not as the manifest has it)"""
    inm, outm = coverage(manifest, keys)
    return inm, outm, [(k, manifest['hashes'][k], hashes.get(k)) for k in inm if not entry_as_manifest(manifest['hashes'][k], hashes.get(k))]


def to_translate(old, new):
    """The keys of the new manifest's hashes a library with the old hashes does not have as they are ({key: hash} each): what a delta build translates"""
    return sorted(k for k, h in new.items() if h == '-' or old.get(k) != h)


def not_built_there(manifest, keys):
    """The keys of a build's failures that the manifest (a full Mac build of this version, or None) has as "-": shaders that did not build there either. A build that
    must hold every shader (DMSH_VK_REQUIRE_ALL, the phone's job) must hold every shader the Mac's build of the same version holds; these do not count against it. → set"""
    if not manifest: return set()
    return {k for k in keys if manifest['hashes'].get(k) == '-'}


def entry_as_manifest(want, got):
    """Whether a library entry's hash (got; None when the library has no entry for the key) is what the manifest has (want: a hash, "-" for a shader that did not build
    in the Mac's build, None when the manifest does not have the key)"""
    return want == got or got is None and want in (None, '-')


def deriv_tranche(closure_without, deriv, total):
    """[re4-batch4-v1] How much of the derivative class a repair may also retranslate without passing the
    quarter a repair may hold (closure * 4 <= total), pure: the derivative keys not already in the closure,
    in key order, up to the budget the closure without them leaves. -> (selected set, deferred count). A
    deferred shader keeps its folded derivative in the repaired library and is selected again by the next
    repair (its signature is still there; a retranslated one has no OpDPdx left), so the class drains over
    repairs instead of failing this one past the quarter. The vec4_32 closure it rides on is a subset of
    CI48's (changed 7,924, closure 8,451 of 42,313, quarter 10,578), so the budget is at least the 2,127
    CI48 left, before the split/nonvec/alpha reselection batch4 drops is counted."""
    budget = total // 4 - len(set(closure_without))
    rest = sorted(set(deriv) - set(closure_without))
    take = rest[:max(budget, 0)]
    return set(take), len(rest) - len(take)


def repair_keys(keys, index, stage_of, facts, prev_facts, pairs, prev_pairs, vs_of, noslot=(), iface_partners=()):
    """A repair build's changed set [re4-repair-v1], pure: the shaders an older library of the same ABI does not already hold as they now are.
    keys this build's keys, index the older Library's index, stage_of key -> stage, facts / prev_facts the current and previous split's facts
    rows (prev_facts None when no previous tables were kept), pairs / prev_pairs their vertex -> pixel pair sets, vs_of pixel -> vertex.
    failed is what the older library lacks (its per-shader results are gone; the index is the record), changed the keys whose facts row
    differs and the vertex shaders whose paired pixel set differs, and the closure adds only the partners a translated shader's interface
    can move: a mesh seed's facts pair pixel shaders (their per-primitive inputs are decorated from the mesh outputs) and a failed pixel
    shader's vertex shaders (their outputs are padded from its inputs). One step, never iterated, all within keys.
    [re4-batch3-v1] iface_partners names the pixel shaders whose interface shape itself changes (the batch2
    'split'/'vec4_32' classes: locations move), so only they close over their vertex partners. A 'nonvec' or
    'alpha_half' pixel shader keeps its located array IO unsplit at the same locations (only the phys ALD/AST
    component step inside it changes), so its vertex partner's outputs already match and reusing it byte for
    byte is sound; closing over every such partner pushed CI47's closure to 11,441 of 42,313, past the
    quarter a repair may hold, and the repair failed after minutes of scanning, every retry the same.
    -> {'failed': set, 'changed': set, 'closure': set}"""
    keys = set(keys)
    failed = keys - set(index)
    changed, facts_changed = set(), set()
    if prev_facts is not None:
        facts_changed = {k for k in keys if facts.get(k) != prev_facts.get(k)}
        changed |= facts_changed
    if prev_pairs is not None:
        changed |= {k for k in keys if stage_of.get(k) == 'vs' and set(pairs.get(k, ())) != set(prev_pairs.get(k, ()))}
    changed |= {k for k in noslot if k in keys and k in index}   # [re4-storage-v1] noslot SBUF: retranslate, never reuse
    closure = failed | changed
    for k in list(closure):
        if stage_of.get(k) == 'ms':
            closure |= {p for p in (facts.get(k) or {}).get('pair', ()) if p in keys}
    partners = failed | facts_changed | {k for k in iface_partners if k in keys}
    for k in list(closure & partners):
        if stage_of.get(k) == 'ps':
            closure |= {v for v in vs_of.get(k, ()) if v in keys}
    return {'failed': failed, 'changed': changed, 'closure': closure}


def reused_result(library, stage, entry):
    """One older library entry (Library.entry) as a build result's (reflection, modules): the entry with its file positions zeroed, its
    binding records and c1 bytes, and its modules as stored, so write_library lays it out again byte for byte (the delta and the repair)"""
    _key, e, b, c1, mods = entry
    return {'stage': stage, 'reused': library.version, 'lib': {'entry': zeroed(e).hex(), 'binds': b.hex(), 'c1': c1.hex()}}, mods


def reused_result_lazy(library, stage, entry, stored):
    """reused_result for entry_lazy: modules as stored(path, offset, length) lazy readers (vk_android_build.Stored), never copied."""
    _key, e, b, c1, mods = entry
    return {'stage': stage, 'reused': library.version, 'lib': {'entry': zeroed(e).hex(), 'binds': b.hex(), 'c1': c1.hex()}}, \
        [(v, size, stored(library.payload_path, off, ln), codec, None) for v, size, off, ln, codec in mods]
