package dev.nxnative.android;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.List;

/**
 * The Prepare census embedded at Play (ShaderCensus): only the last shaders.log run's filtered lines, the library's no-slot SBUF count by
 * stage, and the not-built shaders by key and stage (map minus library). Run by dm/tools/tests/test_android_shader_census.py, which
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

        // A library of 3 entries (vs/ps/ms) and 4 bindings: entry 1 (ps) holds a no-slot SBUF, entry 2 (ms) a no-slot texture,
        // entry 0 a plain SBUF. Header 128, entries at 128 (64 each), bindings after them (24 each: kind at 0, flags at 5).
        byte[] lib = new byte[128 + 3 * 64 + 4 * 24];
        put32(lib, 0, 0x4B56534DL);
        put32(lib, 4, 1);
        put32(lib, 72, 3); put32(lib, 76, 128); put32(lib, 80, 4); put32(lib, 84, 128 + 3 * 64);
        long[] keys = {0x11, 0x22, 0x33};
        int[] stages = {0, 4, 7};
        int[] bindAt = {0, 1, 3};
        int[] bindN = {1, 2, 1};
        for (int i = 0; i < 3; i++) {
            int o = 128 + i * 64;
            put64(lib, o, keys[i]);
            lib[o + 16] = (byte) stages[i];
            put32(lib, o + 24, bindAt[i]);
            lib[o + 28] = (byte) bindN[i];
        }
        int b = 128 + 3 * 64;
        lib[b] = 5;                       // SBUF, decoded
        lib[b + 24] = 5; lib[b + 24 + 5] = 8;    // SBUF, BF_NOSLOT
        lib[b + 48] = 5;                  // SBUF, decoded (same shader as above)
        lib[b + 72] = 8; lib[b + 72 + 5] = 8;    // another kind, BF_NOSLOT
        File libFile = new File(dir, "dmsh_vk.lib");
        Files.write(libFile.toPath(), lib);

        File map = new File(dir, "shader_map.tsv");
        Files.write(map.toPath(), String.join("\n",
                "# comment",
                "vs.bin\t0\t0\t0000000000000011\t0",
                "ps.bin\t0\t0\t0000000000000022\t0",
                "ms.bin\t0\t0\t0000000000000033\t0",
                "ps.bin\t0\t0\t00000000000000aa\t0",
                "ms.bin\t0\t0\t00000000000000bb\t0",
                "cs.bin\t0\t0\t00000000000000cc\t0").getBytes(StandardCharsets.UTF_8));

        List<String> lines = ShaderCensus.lines(log, "the work folder beside the dump", libFile, map);
        String all = String.join("\n", lines);
        check(lines.stream().allMatch(l -> l.startsWith(ShaderCensus.MARK)), "every line carries the marker");
        check(!all.contains("994"), "the earlier run's census is not embedded: " + all);
        check(!all.contains("progress"), "progress lines are filtered out");
        check(!all.contains("unrelated"), "unrelated lines are filtered out");
        check(all.contains("2 step runs"), "both runs counted, the last embedded");
        check(all.contains("still_failed=13"), "the repair verdict is embedded");
        check(all.contains("e.g. 00000000000000aa"), "the failed example key and reason are embedded");
        check(all.contains("fail [spirv-val failed] 8 (ps=8)"), "the failure group class, stage and count are embedded");
        check(all.contains("noslot_sbuf_shaders=1") && all.contains("noslot_sbuf_bindings=1")
                && all.contains("noslot_any_shaders=2") && all.contains("noslot_any_bindings=2")
                && all.contains("noslot_sbuf_by_stage ps=1"), "library no-slot counts by stage: " + all);
        check(all.contains("missing=3") && all.contains("by_stage cs=1 ms=1 ps=1"), "not-built count by stage: " + all);
        check(all.contains("not-built 1/3: 00000000000000aa stage=ps")
                && all.contains("not-built 2/3: 00000000000000bb stage=ms")
                && all.contains("not-built 3/3: 00000000000000cc stage=cs"), "not-built keys named with stages: " + all);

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
