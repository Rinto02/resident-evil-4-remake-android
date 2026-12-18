package dev.nxnative.android;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.List;

/**
 * The Prepare census embedded at Play (ShaderCensus): only the last shaders.log run's filtered lines, the library's no-slot SBUF count by
 * stage, [re4-imgpush-v1]'s full no-slot/unknown parse correlated to SPIR-V names (verdict c24/absent/inconclusive/skipped), and the not-built
 * shaders by key and stage (map minus library). Run by dm/tools/tests/test_android_shader_census.py, which
 * compiles this with ShaderCensus.java alone.
 */
public final class ShaderCensusJvmTest {
    static int n;

    static void check(boolean ok, String what) {
        if (!ok) { System.out.println("FAIL: " + what); System.exit(1); }
        n++;
    }

    static void put32(byte[] b, int o, long v) { for (int i = 0; i < 4; i++) b[o + i] = (byte) (v >> 8 * i); }
    static void put64(byte[] b, int o, long v) { for (int i = 0; i < 8; i++) b[o + i] = (byte) (v >> 8 * i); }

    /** A SPIR-V module holding one descriptor variable: OpName, OpDecorate Binding/DescriptorSet ([re4-imgpush-v1]'s correlation) */
    static byte[] spv(String name, int binding) {
        byte[] nb = (name + "\0").getBytes(StandardCharsets.UTF_8);
        int nw = (nb.length + 3) / 4;
        byte[] b = new byte[(5 + 2 + nw + 8) * 4];
        put32(b, 0, 0x07230203L); put32(b, 4, 0x00010000); put32(b, 12, 16);
        int at = 5;
        put32(b, at * 4, ((2 + nw) << 16) | 5); put32(b, (at + 1) * 4, 7);
        System.arraycopy(nb, 0, b, (at + 2) * 4, nb.length);
        at += 2 + nw;
        put32(b, at * 4, (4 << 16) | 71); put32(b, (at + 1) * 4, 7); put32(b, (at + 2) * 4, 33); put32(b, (at + 3) * 4, binding);
        put32(b, (at + 4) * 4, (4 << 16) | 71); put32(b, (at + 5) * 4, 7); put32(b, (at + 6) * 4, 34); put32(b, (at + 7) * 4, 0);
        return b;
    }

    /** A one-entry library whose only binding is a no-slot storage image at set 0 binding 6; name null = no module at all */
    static File smallLib(File dir, String file, String name) throws Exception {
        byte[] m = name == null ? new byte[0] : spv(name, 6);
        int entryOff = 128, bindOff = entryOff + 64, modOff = bindOff + 24, blobOff = modOff + 16;
        byte[] lib = new byte[blobOff + m.length];
        put32(lib, 0, 0x4B56534DL); put32(lib, 4, 1);
        put32(lib, 72, 1); put32(lib, 76, entryOff); put32(lib, 80, 1); put32(lib, 84, bindOff);
        put32(lib, 88, name == null ? 0 : 1); put32(lib, 92, modOff); put64(lib, 96, blobOff); put64(lib, 104, m.length);
        put64(lib, entryOff, 0x77);
        lib[entryOff + 16] = 5;                          // cs
        lib[entryOff + 17] = (byte) (name == null ? 0 : 1);
        put32(lib, entryOff + 24, 0); lib[entryOff + 28] = 1;
        lib[bindOff] = 10; lib[bindOff + 1] = 3; lib[bindOff + 2] = 6; lib[bindOff + 5] = 9; lib[bindOff + 6] = 1;
        lib[bindOff + 8] = -1; lib[bindOff + 9] = -1;
        if (name != null) {
            put32(lib, modOff + 4, m.length); put32(lib, modOff + 8, m.length);
            System.arraycopy(m, 0, lib, blobOff, m.length);
        }
        File f = new File(dir, file);
        Files.write(f.toPath(), lib);
        return f;
    }

    public static void main(String[] a) throws Exception {
        File dir = Files.createTempDirectory("shader-census").toFile();
        File log = new File(dir, "shaders.log");
        Files.write(log.toPath(), String.join("\n",
                "== 2026-12-16 10:00:00 old: dm/gfx/tools/vk_android_build.py x",
                "[re4-diag-v2] failure groups: 9 groups, 994 shaders",
                "progress 10 42313 translate",
                "== 2026-12-17 10:00:00 new: dm/gfx/tools/vk_android_build.py x",
                "[re4-storage-v1] repair retranslates 266 changed/noslot shaders; census histogram below names cb_slot/cb_offset",
                "[re4-repair-v1] result reused=42000 translated_ok=300 still_failed=13 full:no",
                "[RED] spirv-val failed: 8 shaders, e.g. 00000000000000aa: more than 64 bindings",
                "progress 42313 42313 done",
                "shaders 42313: ok 42300, spirv-val failed 8, translation failed 5",
                "  by stage: ps 20000/20005, ms 100/103",
                "[re4-diag-v2] failure groups: 3 groups, 13 shaders (every group)",
                "[re4-diag-v2] fail [spirv-val failed] 8 (ps=8) more than 64 bindings",
                "[re4-diag-v2] no-slot SBUF by translator cb_slot/cb_offset: ps cb_slot=24 cb_offset=0 index=3 reg=None rw=True bindings=266 shaders=266",
                "shaders with a binding whose slot was not decoded 266, with an unrecognized binding kind 0",
                "some unrelated line").getBytes(StandardCharsets.UTF_8));

        // A library of 6 entries and 7 bindings: entry 1 (ps) holds a no-slot SBUF, entry 2 (ms) a no-slot texture, entries 3/5 (cs) a
        // no-slot and an unknown storage image whose SPIR-V names put their handles in c[24] ([re4-imgpush-v1], entry 3's module zstd-stored),
        // entry 4 (cs) a no-slot storage image from c[3], entry 0 a plain SBUF. Header 128, entries at 128 (64 each), bindings after them
        // (24 each: kind 0, desc 1, binding 2, set 4, flags 5, count 6, reg 8, off 10, skind 12, dim 13), modules (16 each), then the blob.
        byte[][] spv = {
                spv("ps_s0", 260), spv("ms_t_cb2_10", 0), null, spv("cs_i_cb3_10", 6), spv("cs_i_cb24_20", 7)};
        // entry 3's module (cs_i_cb24_0 at set 0 binding 5, 72 bytes of SPIR-V) as one zstd frame, as the library stores it
        byte[] c24z = {(byte) 0x28, (byte) 0xb5, 0x2f, (byte) 0xfd, 0x24, 0x48, (byte) 0x8d, 0x01, 0x00, (byte) 0xf2, 0x03, 0x0a, 0x11,
                (byte) 0xa0, (byte) 0xab, 0x35, (byte) 0xa3, 0x06, (byte) 0x90, 0x0a, 0x01, (byte) 0xf7, (byte) 0x98, 0x19, (byte) 0xd2,
                0x46, 0x4e, (byte) 0xb5, 0x6d, (byte) 0xa7, (byte) 0xff, 0x62, 0x3a, (byte) 0xf1, 0x2a, 0x54, 0x1e, (byte) 0x96, 0x20,
                (byte) 0xcb, 0x19, 0x63, (byte) 0xcd, (byte) 0xbd, 0x52, (byte) 0xfa, 0x0f, (byte) 0xff, 0x5c, 0x06, 0x10, 0x04, 0x01,
                0x00, 0x37, (byte) 0xc5, (byte) 0x84, 0x02, 0x70, 0x14, (byte) 0xdf, (byte) 0xe1};
        int blobSize = c24z.length;
        for (byte[] m : spv) if (m != null) blobSize += m.length;
        int entryOff = 128, bindOff = entryOff + 6 * 64, modOff = bindOff + 7 * 24, blobOff = modOff + 5 * 16;
        byte[] lib = new byte[blobOff + blobSize];
        put32(lib, 0, 0x4B56534DL);
        put32(lib, 4, 1);
        put32(lib, 72, 6); put32(lib, 76, entryOff); put32(lib, 80, 7); put32(lib, 84, bindOff);
        put32(lib, 88, 5); put32(lib, 92, modOff); put64(lib, 96, blobOff); put64(lib, 104, blobSize);
        long[] keys = {0x11, 0x22, 0x33, 0x44, 0x55, 0x66};
        int[] stages = {0, 4, 7, 5, 5, 5};
        int[] bindAt = {0, 1, 3, 4, 5, 6};
        int[] bindN = {1, 2, 1, 1, 1, 1};
        int[] modAt = {0, 0, 1, 2, 3, 4};
        int[] modN = {0, 1, 1, 1, 1, 1};
        for (int i = 0; i < 6; i++) {
            int o = entryOff + i * 64;
            put64(lib, o, keys[i]);
            lib[o + 16] = (byte) stages[i];
            lib[o + 17] = (byte) modN[i];
            put32(lib, o + 20, modAt[i]);
            put32(lib, o + 24, bindAt[i]);
            lib[o + 28] = (byte) bindN[i];
        }
        // kind, desc, binding, flags (8 = BF_NOSLOT, 9 = +RW), reg
        int[][] binds = {
                {5, 7, 0, 0, 0},        // SBUF, decoded
                {5, 7, 260, 9, -1},     // SBUF, BF_NOSLOT (ps_s0)
                {5, 7, 261, 0, 1},      // SBUF, decoded (same shader as above)
                {8, 2, 0, 8, -1},       // TEX, BF_NOSLOT (ms_t_cb2_10)
                {10, 3, 5, 9, -1},      // IMG storage-image, BF_NOSLOT (cs_i_cb24_0)
                {10, 3, 6, 9, -1},      // IMG storage-image, BF_NOSLOT (cs_i_cb3_10)
                {255, 3, 7, 1, -1}};    // unknown storage-image (cs_i_cb24_20)
        for (int i = 0; i < binds.length; i++) {
            int o = bindOff + i * 24;
            lib[o] = (byte) binds[i][0]; lib[o + 1] = (byte) binds[i][1];
            lib[o + 2] = (byte) binds[i][2]; lib[o + 3] = (byte) (binds[i][2] >> 8);
            lib[o + 5] = (byte) binds[i][3];
            lib[o + 6] = 1;                              // count
            lib[o + 8] = (byte) binds[i][4]; lib[o + 9] = (byte) (binds[i][4] >> 8);
        }
        int blobAt = 0;
        for (int i = 0; i < 5; i++) {
            byte[] m = i == 2 ? c24z : spv[i];
            int o = modOff + i * 16;
            put32(lib, o, blobAt);                       // off in the blob
            put32(lib, o + 4, i == 2 ? 72 : m.length);   // SPIR-V bytes
            put32(lib, o + 8, m.length);                 // stored bytes
            lib[o + 13] = (byte) (i == 2 ? 1 : 0);       // codec: zstd / raw
            System.arraycopy(m, 0, lib, blobOff + blobAt, m.length);
            blobAt += m.length;
        }
        File libFile = new File(dir, "dmsh_vk.lib");
        Files.write(libFile.toPath(), lib);

        File map = new File(dir, "shader_map.tsv");
        Files.write(map.toPath(), String.join("\n",
                "# comment",
                "vs.bin\t0\t0\t0000000000000011\t0",
                "ps.bin\t0\t0\t0000000000000022\t0",
                "ms.bin\t0\t0\t0000000000000033\t0",
                "cs.bin\t0\t0\t0000000000000044\t0",
                "cs.bin\t0\t0\t0000000000000055\t0",
                "cs.bin\t0\t0\t0000000000000066\t0",
                "ps.bin\t0\t0\t00000000000000aa\t0",
                "ms.bin\t0\t0\t00000000000000bb\t0",
                "cs.bin\t0\t0\t00000000000000cc\t0").getBytes(StandardCharsets.UTF_8));

        List<String> lines = ShaderCensus.lines(log, "the work folder beside the dump", libFile, map);
        String all = String.join("\n", lines);
        check(lines.stream().allMatch(l -> l.startsWith(ShaderCensus.MARK)), "every line carries the marker");
        check(!all.contains("994 shaders"), "the earlier run's census is not embedded: " + all);   // not bare 994: the temp path can hold it (CI67 flake)
        check(!all.contains("progress"), "progress lines are filtered out");
        check(!all.contains("unrelated"), "unrelated lines are filtered out");
        check(all.contains("2 step runs"), "both runs counted, the last embedded");
        check(all.contains("still_failed=13"), "the repair verdict is embedded");
        check(all.contains("e.g. 00000000000000aa"), "the failed example key and reason are embedded");
        check(all.contains("fail [spirv-val failed] 8 (ps=8)"), "the failure group class, stage and count are embedded");
        check(all.contains("noslot_sbuf_shaders=1") && all.contains("noslot_sbuf_bindings=1")
                && all.contains("noslot_any_shaders=4") && all.contains("noslot_any_bindings=4")
                && all.contains("noslot_sbuf_by_stage ps=1"), "library no-slot counts by stage: " + all);
        // [re4-imgpush-v1]: the full parse, each binding correlated to its SPIR-V name (entry 3's module zstd-stored), the c[24] verdict
        check(all.contains("[re4-imgpush-v1] full no-slot parse: noslot_bindings=4 unknown_bindings=1 records=5"),
                "imgpush full parse counts: " + all);
        check(all.contains("group stage=cs kind=img desc=storage-image reg=-1") && all.contains("group stage=ps kind=sbuf desc=storage-buffer reg=-1"),
                "imgpush groups name stage/kind/desc/reg: " + all);
        check(all.contains("name=cs_i_cb24_0 bank=c[24]") && all.contains("name=cs_i_cb24_20 bank=c[24]")
                && all.contains("name=cs_i_cb3_10 bank=c[3]") && all.contains("name=ps_s0"), "imgpush examples correlate names and banks: " + all);
        check(all.contains("verdict=c24 c24_img_bindings=2 c24_img_shaders=2") && all.contains("correlated=5/5")
                && all.contains("named_nonimage_bindings=1") && all.contains("other_bank_bindings=2"),
                "imgpush verdict c24 with every binding correlated: " + all);
        // DM_VK_IMGPUSH_CENSUS=0: the parse stands, the module scan is skipped
        String skipped = String.join("\n", ShaderCensus.lines(log, "x", libFile, map, false));
        check(skipped.contains("full no-slot parse") && skipped.contains("verdict=skipped"), "imgpush skipped by its switch: " + skipped);
        check(all.contains("missing=3") && all.contains("by_stage cs=1 ms=1 ps=1"), "not-built count by stage: " + all);
        check(all.contains("not-built 1/3: 00000000000000aa stage=ps")
                && all.contains("not-built 2/3: 00000000000000bb stage=ms")
                && all.contains("not-built 3/3: 00000000000000cc stage=cs"), "not-built keys named with stages: " + all);

        // [re4-imgpush-v1] absent: the only no-slot binding correlates to a c[3] image handle; inconclusive: no module to correlate it from
        String absent = String.join("\n", ShaderCensus.lines(log, "x", smallLib(dir, "absent.lib", "cs_i_cb3_10"), map));
        check(absent.contains("verdict=absent") && absent.contains("c24_img_bindings=0") && absent.contains("correlated=1/1"),
                "imgpush verdict absent: " + absent);
        String inconclusive = String.join("\n", ShaderCensus.lines(log, "x", smallLib(dir, "inconclusive.lib", null), map));
        check(inconclusive.contains("verdict=inconclusive") && inconclusive.contains("module_failures=1"),
                "imgpush verdict inconclusive without a module: " + inconclusive);

        // Missing inputs are named lines, never an exception (Play is never blocked)
        String none = String.join("\n", ShaderCensus.lines(null, "nowhere", null, null));
        check(none.contains("no shaders.log found") && none.contains("no played shader library")
                && none.contains("no shader_map.tsv"), "missing inputs named: " + none);
        File bad = new File(dir, "bad.lib");
        Files.write(bad.toPath(), new byte[200]);
        String badAll = String.join("\n", ShaderCensus.lines(log, "x", bad, map));
        check(badAll.contains("could not be counted") && badAll.contains("cannot be named"), "a damaged library is a line: " + badAll);

        System.out.println("ShaderCensusJvmTest ok " + n);
    }
}
