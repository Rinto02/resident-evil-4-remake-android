package dev.nxnative.android;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * [re4-census-v1] The last Prepare shaders step's census, embedded in the game's own log at Play so one returned log settles what a separate
 * shaders.log used to be asked for: the filtered lines of the last run in shaders.log (the [re4-diag-v2] census with its failure groups,
 * [re4-storage-v1] / [re4-repair-v1] lines, the [RED] level examples naming a failed shader and its reason, [retry] lines, and the summary
 * counts), the played library's no-slot SBUF count read from its binding table (kind SBUF with BF_NOSLOT, dmsh_abi_vk.h; the shaders whose
 * storage slot was not decoded at translation, counted by stage), [re4-imgpush-v1] the full no-slot/unknown binding parse with each such
 * binding correlated to its SPIR-V variable name through the module's OpName/OpDecorate (set/binding) in the played library, settling whether
 * a c[24] push-constant storage-image handle is among them (verdict c24 / absent / inconclusive; DM_VK_IMGPUSH_CENSUS=0 skips the module scan),
 * and the shaders the library lacks against the profile's shader_map.tsv
 * (key and stage: the not-built set by identity, which the census only groups). Read-only and bounded; every failure is a line, never an
 * exception, and the caller runs it off the Play path. No Android classes: ShaderCensusJvmTest runs it on the JVM
 * (dm/tools/tests/test_android_shader_census.py).
 */
final class ShaderCensus {
    static final String MARK = "[re4-census-v1]";
    static final String IMGPUSH = "[re4-imgpush-v1]";
    private static final int MAX_LINES = 400;        // filtered lines kept from the last run (the census is tens of lines)
    private static final int MAX_LINE = 600;         // characters of one embedded line
    private static final int MAX_FAILED = 64;        // not-built keys named (13 expected; more is a count and the first ones)
    private static final int MAGIC = 0x4B56534D;     // dmsh_abi_vk.h DMSH_VK_LIB_MAGIC / LIB_VERSION / ENTRY_SIZE / BIND_SIZE
    private static final int KIND_SBUF = 5, BF_NOSLOT = 8;
    private static final String[] STAGE = {"vs", "hs", "ds", "gs", "ps", "cs", "ts", "ms"};

    private ShaderCensus() {}

    /**
     * The lines to note, each already carrying MARK. shadersLog / library / shaderMap may be null or missing: that is named, not hidden.
     * logSource says which candidate the log came from (the work folder beside the dump, or the remembered job).
     */
    static List<String> lines(File shadersLog, String logSource, File library, File shaderMap) {
        return lines(shadersLog, logSource, library, shaderMap, true);
    }

    /** imgpush: [re4-imgpush-v1]'s SPIR-V scan of the no-slot/unknown bindings' modules (DM_VK_IMGPUSH_CENSUS, default on) */
    static List<String> lines(File shadersLog, String logSource, File library, File shaderMap, boolean imgpush) {
        List<String> out = new ArrayList<>();
        try {
            logLines(out, shadersLog, logSource);
        } catch (Throwable e) {
            out.add(MARK + " shaders.log census could not be read (" + e + "); Play is not blocked by this");
        }
        Set<String> libKeys = new HashSet<>();
        try {
            libraryLines(out, library, libKeys, imgpush);
        } catch (Throwable e) {
            out.add(MARK + " library no-slot count could not be read (" + e + ")");
        }
        try {
            missingLines(out, shaderMap, library, libKeys);
        } catch (Throwable e) {
            out.add(MARK + " not-built shaders could not be named from the shader map (" + e + ")");
        }
        return out;
    }

    // ---- shaders.log: the last run only (PackService appends a "== <date> ..." header per step run) ----

    private static void logLines(List<String> out, File log, String source) {
        if (log == null || !log.isFile()) {
            out.add(MARK + " no shaders.log found (" + source + "): the Prepare census is not embedded; the library counts below still stand");
            return;
        }
        List<String> kept = new ArrayList<>();
        String header = null;
        long dropped = 0, runs = 0;
        try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream(log), StandardCharsets.UTF_8), 1 << 16)) {
            String l;
            while ((l = r.readLine()) != null) {
                if (l.startsWith("== ")) {   // a new step run: only the last one's census is this pack's
                    header = l;
                    kept.clear();
                    dropped = 0;
                    runs++;
                    continue;
                }
                if (!keep(l)) continue;
                if (kept.size() < MAX_LINES) kept.add(clip(l));
                else dropped++;
            }
        } catch (IOException e) {
            out.add(MARK + " shaders.log (" + source + ") could not be read whole: " + e.getMessage());
        }
        out.add(MARK + " last shaders.log census from " + source + " (" + log.getPath() + ", " + log.length() + " bytes, "
                + runs + " step run" + (runs == 1 ? "" : "s") + " in the file; the last run's filtered lines follow)");
        if (header != null) out.add(MARK + " last run: " + clip(header));
        if (kept.isEmpty()) out.add(MARK + " the last run left no census lines (no [re4-diag-v2] / summary / failure lines): it may not have reached the shader build");
        for (String l : kept) out.add(MARK + " " + l);
        if (dropped > 0) out.add(MARK + " " + dropped + " further filtered census lines dropped at the " + MAX_LINES + "-line cap");
    }

    /** A line worth embedding: the census, the repair/storage verdicts, failed-shader examples and the summary counts; never progress lines */
    static boolean keep(String l) {
        if (l.startsWith("progress ")) return false;
        return l.contains("[re4-diag-v2]") || l.contains("[re4-storage-v1]") || l.contains("[re4-repair-v1]")
                || l.contains("[re4-clean-v1]") || l.startsWith("[retry]")
                || l.matches("shaders \\d+:.*") || l.startsWith("  by stage:")
                || l.startsWith("translating ") || l.startsWith("delta:") || l.startsWith("kept from older libraries:")
                || l.startsWith("shaders with a binding whose slot was not decoded")
                || l.startsWith("most set-0 bindings in one shader:")
                || l.startsWith("[RED]") && (l.contains("shaders") || l.contains("e.g.") || l.contains("did not build")
                        || l.contains("not in the package") || l.contains("no library written"));
    }

    private static String clip(String l) {
        String s = l.replaceFirst("\\s+$", "");
        return s.length() <= MAX_LINE ? s : s.substring(0, MAX_LINE) + " …[clipped]";
    }

    // ---- the played library: no-slot SBUF shaders/bindings by stage, its keys, and [re4-imgpush-v1] ----

    private static long u32(byte[] h, int o) { return (h[o] & 0xffL) | (h[o + 1] & 0xffL) << 8 | (h[o + 2] & 0xffL) << 16 | (h[o + 3] & 0xffL) << 24; }
    private static long u64(byte[] h, int o) { return u32(h, o) | u32(h, o + 4) << 32; }
    private static int i16(byte[] h, int o) { return (short) ((h[o] & 0xff) | (h[o + 1] & 0xff) << 8); }
    private static int u16(byte[] h, int o) { return (h[o] & 0xff) | (h[o + 1] & 0xff) << 8; }

    // dmsh_abi_vk.h DMSH_VK_KIND_* / VkDescriptorType, for the [re4-imgpush-v1] full parse
    private static final String[] KIND = {"none", "cbuf", "c1", "drvcb", "support", "sbuf", "sbuf_ubo", "ubo_ptr", "tex", "tbuf", "img", "samp",
            "samp_tex", "samp_id", "tex_ubo", "samp_ubo", "tex_c2a", "samp_c2a", "tex_pool", "samp_pool", "gmem_map", "gmem_log", "shared_spill",
            "img_ubo", "tbuf_ubo"};
    private static final String[] DESC = {"sampler", "combined", "sampled", "storage-image", "uniform-texel", "storage-texel", "uniform-buffer",
            "storage-buffer", "uniform-buffer-dynamic", "storage-buffer-dynamic", "input-attachment"};
    private static String kindName(int k) { return k == 255 ? "unknown" : k >= 0 && k < KIND.length ? KIND[k] : "kind" + k; }
    private static String descName(int d) { return d >= 0 && d < DESC.length ? DESC[d] : "desc" + d; }

    /** One no-slot or unknown binding record (dmsh_vk_bind, 24 bytes), with the entry that holds it once the entry scan reaches it */
    private static final class Rec {
        long index, bytes;
        int kind, desc, binding, set, flags, count, reg, off, skind, dim, sreg, soff;
        String key, stage;
        long mod;
        int modCount;
        String name;          // its SPIR-V variable's OpName, correlated by (set, binding); null = not correlated
        String cls = "unscanned";   // c24-img / c24-tex / c24-samp / other-bank / named / unparsed / unnamed / unscanned
        int bank = -1, sampBank = -1, handleType = -1;
    }

    private static final int MAX_RECS = 100_000;       // no-slot/unknown records kept for the full parse (8 shaders / 21 bindings expected)
    private static final int MAX_GROUPS = 64, MAX_EXAMPLES = 32;
    private static final int MAX_SCAN_ENTRIES = 512;   // entries whose modules the SPIR-V scan reads
    private static final long MAX_SCAN_BYTES = 64L << 20, MAX_MODULE_BYTES = 16L << 20;
    // A texture/image/sampler handle's bank is in its SPIR-V name (<stage>_<t|i|s>..._cb<slots>_<handle>, dmsh_build.py decode_tex: the low 16 bits
    // of slots the texture/image bank, the high 16 less one a separate sampler's, the handle's top 4 bits its type); _tcb_ is the c[2] table
    private static final Pattern HANDLE_NAME = Pattern.compile("[a-z]+_([tis])\\w*?_(?:cb(\\d+)|tcb)_([0-9A-Fa-f]+)");

    private static void libraryLines(List<String> out, File lib, Set<String> libKeys, boolean imgpush) {
        if (lib == null || !lib.isFile()) {
            out.add(MARK + " no played shader library file: its no-slot count is unknown");
            out.add(MARK + " " + IMGPUSH + " verdict=inconclusive (no played library to correlate)");
            return;
        }
        byte[] h = new byte[128];
        try (RandomAccessFile f = new RandomAccessFile(lib, "r")) {
            if (f.length() < h.length) throw new IOException("shorter than the library header");
            f.readFully(h);
            if ((int) u32(h, 0) != MAGIC || u32(h, 4) != 1) throw new IOException("not a dmsh_vk library this app reads");
            long entries = u32(h, 72), entryOff = u32(h, 76), binds = u32(h, 80), bindOff = u32(h, 84);
            long mods = u32(h, 88), modOff = u32(h, 92), blobOff = u64(h, 96), blobSize = u64(h, 104);
            long size = f.length();
            if (entries > 2_000_000 || binds > 20_000_000 || entryOff + entries * 64 > size || bindOff + binds * 24 > size)
                throw new IOException("library tables out of the file (entries=" + entries + " bindings=" + binds + ")");
            // The binding table once: which binding indexes are a no-slot SBUF, which are no-slot at all, and [re4-imgpush-v1] every no-slot or
            // unknown record whole (kind/desc/set/binding/flags/count/reg/off/skind/dim/sreg/soff/bytes), bounded
            boolean[] sbufNoslot = new boolean[(int) binds], anyNoslot = new boolean[(int) binds];
            long sbufBinds = 0, anyBinds = 0, unknownBinds = 0, recOverflow = 0;
            Map<Long, Rec> recs = new HashMap<>();
            f.seek(bindOff);
            byte[] chunk = new byte[24 * 8192];
            for (long done = 0; done < binds;) {
                int n = (int) Math.min(8192, binds - done);
                f.readFully(chunk, 0, n * 24);
                for (int i = 0; i < n; i++) {
                    int o = i * 24;
                    int kind = chunk[o] & 0xff, flags = chunk[o + 5] & 0xff;
                    boolean noslot = (flags & BF_NOSLOT) != 0, unknown = kind == 255;
                    if (noslot) {
                        anyNoslot[(int) (done + i)] = true;
                        anyBinds++;
                        if (kind == KIND_SBUF) { sbufNoslot[(int) (done + i)] = true; sbufBinds++; }
                    }
                    if (unknown) unknownBinds++;
                    if (!noslot && !unknown) continue;
                    if (recs.size() >= MAX_RECS) { recOverflow++; continue; }
                    Rec r = new Rec();
                    r.index = done + i;
                    r.kind = kind; r.desc = chunk[o + 1] & 0xff; r.binding = u16(chunk, o + 2); r.set = chunk[o + 4] & 0xff;
                    r.flags = flags; r.count = u16(chunk, o + 6); r.reg = i16(chunk, o + 8); r.off = u16(chunk, o + 10);
                    r.skind = chunk[o + 12] & 0xff; r.dim = chunk[o + 13] & 0xff; r.sreg = i16(chunk, o + 14);
                    r.soff = u16(chunk, o + 16); r.bytes = u32(chunk, o + 20);
                    recs.put(r.index, r);
                }
                done += n;
            }
            Map<String, Long> byStage = new TreeMap<>();
            long sbufShaders = 0, anyShaders = 0;
            f.seek(entryOff);
            byte[] e = new byte[64 * 4096];
            for (long done = 0; done < entries;) {
                int n = (int) Math.min(4096, entries - done);
                f.readFully(e, 0, n * 64);
                for (int i = 0; i < n; i++) {
                    int o = i * 64;
                    String key = String.format(Locale.ROOT, "%016x", u64(e, o));
                    libKeys.add(key);
                    int stage = e[o + 16] & 0xff;
                    String stageName = stage < STAGE.length ? STAGE[stage] : "stage" + stage;
                    long b0 = u32(e, o + 24);
                    int bc = (e[o + 28] & 0xff) | (e[o + 29] & 0xff) << 8;
                    boolean s = false, a = false;
                    for (long j = b0; j < b0 + bc && j < binds; j++) {
                        if (sbufNoslot[(int) j]) s = true;
                        if (anyNoslot[(int) j]) a = true;
                        Rec r = recs.get(j);
                        if (r != null && r.key == null) {
                            r.key = key; r.stage = stageName;
                            r.mod = u32(e, o + 20); r.modCount = e[o + 17] & 0xff;
                        }
                    }
                    if (s) {
                        sbufShaders++;
                        byStage.merge(stageName, 1L, Long::sum);
                    }
                    if (a) anyShaders++;
                }
                done += n;
            }
            StringBuilder stages = new StringBuilder();
            for (Map.Entry<String, Long> en : byStage.entrySet())
                stages.append(stages.length() == 0 ? "" : " ").append(en.getKey()).append('=').append(en.getValue());
            out.add(MARK + " played library " + lib.getPath() + ": entries=" + entries + " bindings=" + binds
                    + " noslot_sbuf_shaders=" + sbufShaders + " noslot_sbuf_bindings=" + sbufBinds
                    + " noslot_any_shaders=" + anyShaders + " noslot_any_bindings=" + anyBinds
                    + " noslot_sbuf_by_stage " + (stages.length() == 0 ? "none" : stages)
                    + " (a no-slot SBUF's storage address is not decoded: its descriptor is left unbound, [re4-storage-v1] reason=noslot)");
            try {
                imgpushLines(out, f, size, mods, modOff, blobOff, blobSize, recs, anyBinds, unknownBinds, recOverflow, imgpush);
            } catch (Throwable ex) {
                out.add(MARK + " " + IMGPUSH + " verdict=inconclusive (the correlation could not be read: " + ex + ")");
            }
        } catch (IOException e) {
            out.add(MARK + " played library " + lib.getPath() + " could not be counted: " + e.getMessage());
        }
    }

    /**
     * [re4-imgpush-v1] The full no-slot/unknown parse grouped by stage/kind/desc/reg/off/skind/dim/count/flags, then each such binding correlated
     * to its SPIR-V variable name (the entry's module in the played library, raw or zstd, OpName by the OpDecorate DescriptorSet/Binding pair the
     * record carries) and the name's bank read: a storage image whose handle bank is c[24] is the push-constant image handle the translator does
     * not decode (img_push). Verdict c24 when one is present, absent when every no-slot/unknown binding correlated and none is one (or there are
     * none), inconclusive when any could not be correlated or named, a module could not be read, or a bound was hit. Bounded throughout.
     */
    private static void imgpushLines(List<String> out, RandomAccessFile f, long size, long mods, long modOff, long blobOff, long blobSize,
                                     Map<Long, Rec> recs, long noslotBinds, long unknownBinds, long recOverflow, boolean imgpush) throws IOException {
        List<Rec> all = new ArrayList<>(recs.values());
        all.sort((x, y) -> Long.compare(x.index, y.index));
        // The full parse, grouped (binding/set vary per shader and are in the examples; everything else the record holds is in the group key)
        Map<String, long[]> groups = new TreeMap<>();       // key -> {bindings}
        Map<String, Set<String>> groupShaders = new TreeMap<>();
        for (Rec r : all) {
            String g = "stage=" + (r.stage == null ? "none" : r.stage) + " kind=" + kindName(r.kind) + " desc=" + descName(r.desc)
                    + " reg=" + r.reg + " off=" + r.off + " skind=" + kindName(r.skind) + " sreg=" + r.sreg + " soff=" + r.soff
                    + " dim=" + r.dim + " count=" + r.count + " flags=" + r.flags + " bytes=" + r.bytes;
            groups.computeIfAbsent(g, k -> new long[1])[0]++;
            if (r.key != null) groupShaders.computeIfAbsent(g, k -> new HashSet<>()).add(r.key);
        }
        out.add(MARK + " " + IMGPUSH + " full no-slot parse: noslot_bindings=" + noslotBinds + " unknown_bindings=" + unknownBinds
                + " records=" + all.size() + (recOverflow > 0 ? " records_dropped=" + recOverflow : "") + " groups=" + groups.size());
        int gn = 0;
        for (Map.Entry<String, long[]> en : groups.entrySet()) {
            if (gn++ >= MAX_GROUPS) break;
            Set<String> sh = groupShaders.get(en.getKey());
            out.add(MARK + " " + IMGPUSH + " group " + en.getKey() + " bindings=" + en.getValue()[0] + " shaders=" + (sh == null ? 0 : sh.size()));
        }
        if (groups.size() > MAX_GROUPS)
            out.add(MARK + " " + IMGPUSH + " " + (groups.size() - MAX_GROUPS) + " further groups not named at the " + MAX_GROUPS + "-group cap");
        if (!imgpush) {
            out.add(MARK + " " + IMGPUSH + " verdict=skipped (DM_VK_IMGPUSH_CENSUS=0: the module scan did not run; the parse above still stands)");
            return;
        }
        // Correlate: one module scan per entry holding a no-slot/unknown binding
        Map<String, List<Rec>> byEntry = new TreeMap<>();
        long orphan = 0;
        for (Rec r : all) {
            if (r.key == null) { orphan++; continue; }
            byEntry.computeIfAbsent(r.key, k -> new ArrayList<>()).add(r);
        }
        long scanned = 0, scanBytes = 0, moduleFailures = 0, capped = 0;
        boolean tablesBad = mods > 4_000_000 || modOff + mods * 16 > size || blobOff > size || blobSize > size - blobOff;
        for (List<Rec> rs : byEntry.values()) {
            if (scanned >= MAX_SCAN_ENTRIES || scanBytes >= MAX_SCAN_BYTES) { capped += rs.size(); continue; }
            Rec first = rs.get(0);
            Map<Long, String> names = null;
            if (!tablesBad && first.modCount > 0 && first.mod + first.modCount <= mods) {
                for (int m = 0; m < first.modCount && names == null; m++) {
                    byte[] mr = new byte[16];
                    f.seek(modOff + (first.mod + m) * 16);
                    f.readFully(mr);
                    long off = u32(mr, 0) | (long) u16(mr, 14) << 32, modSize = u32(mr, 4), stored = u32(mr, 8);
                    int codec = mr[13] & 0xff;
                    if (modSize == 0 || modSize > MAX_MODULE_BYTES || stored > MAX_MODULE_BYTES || off + stored > blobSize) continue;
                    byte[] raw = new byte[(int) stored];
                    f.seek(blobOff + off);
                    f.readFully(raw);
                    byte[] spv;
                    try {
                        spv = codec == 1 ? Zstd.decode(raw, 0, raw.length, -1) : codec == 0 ? raw : null;
                    } catch (IOException ex) {
                        spv = null;
                    }
                    if (spv == null || spv.length != modSize) continue;
                    scanBytes += spv.length;
                    names = spvNames(spv);
                }
            }
            scanned++;
            if (names == null) { moduleFailures++; continue; }
            for (Rec r : rs) {
                r.name = names.get(((long) r.set << 32) | (r.binding & 0xffffffffL));
                classify(r);
            }
        }
        long correlated = 0, c24img = 0, c24tex = 0, c24samp = 0, otherBank = 0, named = 0, unparsed = 0, unnamed = 0;
        Set<String> c24Shaders = new HashSet<>();
        for (Rec r : all) {
            switch (r.cls) {
                case "c24-img": correlated++; c24img++; if (r.key != null) c24Shaders.add(r.key); break;
                case "c24-tex": correlated++; c24tex++; break;
                case "c24-samp": correlated++; c24samp++; break;
                case "other-bank": correlated++; otherBank++; break;
                case "named": correlated++; named++; break;
                case "unparsed": unparsed++; break;
                case "unnamed": unnamed++; break;
                default: break;   // unscanned: capped, orphan, or its module could not be read
            }
        }
        int ex = 0;
        for (Rec r : all) {
            if (ex++ >= MAX_EXAMPLES) break;
            out.add(MARK + " " + IMGPUSH + " binding key=" + (r.key == null ? "none" : r.key) + " stage=" + (r.stage == null ? "none" : r.stage)
                    + " kind=" + kindName(r.kind) + " desc=" + descName(r.desc) + " set=" + r.set + " binding=" + r.binding
                    + " reg=" + r.reg + " off=" + r.off + " skind=" + kindName(r.skind) + " dim=" + r.dim + " flags=" + r.flags
                    + " name=" + (r.name == null ? "none" : r.name) + " bank=" + (r.bank < 0 ? "none" : "c[" + r.bank + "]")
                    + (r.sampBank >= 0 ? " samp_bank=c[" + r.sampBank + "]" : "") + " handle_type=" + r.handleType + " class=" + r.cls);
        }
        if (all.size() > MAX_EXAMPLES)
            out.add(MARK + " " + IMGPUSH + " " + (all.size() - MAX_EXAMPLES) + " further no-slot/unknown bindings not named at the " + MAX_EXAMPLES + "-example cap");
        long total = all.size() + recOverflow;   // a record can be both no-slot and unknown: counted once
        String verdict, why;
        if (c24img > 0) {
            verdict = "c24";
            why = "a c[24] push-constant storage-image handle is in the played library, bound as a dummy: its writes are lost until img_push is decoded";
        } else if (total == 0) {
            verdict = "absent";
            why = "the played library holds no no-slot or unknown binding for one to hide in";
        } else if (correlated == total && recOverflow == 0 && orphan == 0 && moduleFailures == 0 && capped == 0) {
            verdict = "absent";
            why = "every no-slot/unknown binding correlated to a named handle and none is a c[24] storage image";
        } else {
            verdict = "inconclusive";
            why = "not every no-slot/unknown binding could be correlated and named, so a c[24] storage image is neither shown nor ruled out";
        }
        out.add(MARK + " " + IMGPUSH + " verdict=" + verdict + " c24_img_bindings=" + c24img + " c24_img_shaders=" + c24Shaders.size()
                + " c24_tex_bindings=" + c24tex + " c24_samp_bindings=" + c24samp + " other_bank_bindings=" + otherBank + " named_nonimage_bindings=" + named
                + " correlated=" + correlated + "/" + total + " unnamed=" + unnamed + " unparsed=" + unparsed
                + " orphan_records=" + orphan + " module_failures=" + moduleFailures + " capped_bindings=" + capped
                + " scanned_entries=" + scanned + " scanned_bytes=" + scanBytes + " (" + why + ")");
    }

    /** A correlated binding's class from its variable name's bank (HANDLE_NAME); no name or no bank in the name is named, never guessed */
    private static void classify(Rec r) {
        if (r.name == null || r.name.isEmpty()) { r.cls = "unnamed"; return; }
        // A named non-image binding (a storage/uniform buffer, the support buffer, a gmem table) cannot be a push image handle: correlated as named.
        // An image-like kind whose name carries no bank stays unparsed, and blocks an absent verdict
        if (r.kind == 1 || r.kind == 2 || r.kind == 3 || r.kind == 4 || r.kind == 5 || r.kind == 6 || r.kind == 7
                || r.kind == 20 || r.kind == 21 || r.kind == 22
                || r.name.matches("[a-z]+_[sc]\\d+") || r.name.equals("support_buffer")) { r.cls = "named"; return; }
        Matcher m = HANDLE_NAME.matcher(r.name);
        if (!m.find()) { r.cls = "unparsed"; return; }
        String letter = m.group(1);
        long slots, handle;
        try {
            slots = m.group(2) == null ? -1 : Long.parseLong(m.group(2));
            handle = Long.parseLong(m.group(3), 16);
        } catch (NumberFormatException ex) {
            r.cls = "unparsed";
            return;
        }
        r.bank = slots < 0 ? 2 : (int) (slots & 0xffff);
        r.sampBank = slots >= 0 && (slots >> 16) != 0 ? (int) ((slots >> 16) - 1) : -1;
        r.handleType = (int) (handle >> 28);
        if (r.bank == 24 && letter.equals("i") && (r.desc == 3 || r.desc == 5)) r.cls = "c24-img";
        else if (r.bank == 24 && letter.equals("t")) r.cls = "c24-tex";
        else if ((r.bank == 24 && letter.equals("s")) || r.sampBank == 24) r.cls = "c24-samp";
        else r.cls = "other-bank";
    }

    /** (set << 32 | binding) -> OpName of the descriptor variable decorated so; null when the words are not SPIR-V this reads */
    private static Map<Long, String> spvNames(byte[] spv) {
        if (spv.length < 20 || (spv.length & 3) != 0 || u32(spv, 0) != 0x07230203L) return null;
        Map<Long, String> names = new HashMap<>();          // id -> OpName
        Map<Long, long[]> decos = new HashMap<>();          // id -> {set, binding} (-1: not decorated so)
        for (int at = 5; at < spv.length / 4;) {
            long word = u32(spv, at * 4);
            int wc = (int) (word >>> 16), op = (int) (word & 0xffff);
            if (wc == 0 || at + wc > spv.length / 4) return null;
            if (op == 5 && wc >= 3) {                        // OpName id, string
                long id = u32(spv, (at + 1) * 4);
                StringBuilder sb = new StringBuilder();
                for (int b = (at + 2) * 4; b < (at + wc) * 4 && spv[b] != 0; b++) {
                    char ch = (char) (spv[b] & 0xff);
                    sb.append(ch >= 0x20 && ch < 0x7f ? ch : '?');
                    if (sb.length() >= 128) break;
                }
                names.put(id, sb.toString());
            } else if (op == 71 && wc >= 4) {                // OpDecorate id, decoration, value: 33 Binding, 34 DescriptorSet
                long id = u32(spv, (at + 1) * 4), dec = u32(spv, (at + 2) * 4), val = u32(spv, (at + 3) * 4);
                if (dec == 33 || dec == 34) {
                    long[] d = decos.computeIfAbsent(id, k -> new long[] {0, -1});
                    if (dec == 33) d[1] = val; else d[0] = val;
                }
            }
            at += wc;
        }
        Map<Long, String> out = new HashMap<>();
        for (Map.Entry<Long, long[]> en : decos.entrySet()) {
            if (en.getValue()[1] < 0) continue;
            String name = names.get(en.getKey());
            if (name != null) out.putIfAbsent((en.getValue()[0] << 32) | (en.getValue()[1] & 0xffffffffL), name);
        }
        return out;
    }

    // ---- not built, by identity: shader_map.tsv keys the library does not hold ----

    private static void missingLines(List<String> out, File map, File lib, Set<String> libKeys) {
        if (map == null || !map.isFile()) {
            out.add(MARK + " no shader_map.tsv at hand: the not-built shaders are named only by the census failure groups and [RED] examples above");
            return;
        }
        if (lib == null || libKeys.isEmpty()) {
            out.add(MARK + " shader map " + map.getPath() + " is at hand but the library's keys are not: the not-built set cannot be named");
            return;
        }
        Map<String, String> want = new HashMap<>();   // key -> stage (the package file's prefix, as vk_android_build.py's STAGE_OF)
        try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream(map), StandardCharsets.UTF_8), 1 << 16)) {
            String l;
            while ((l = r.readLine()) != null) {
                String[] c = l.split("\t", 6);
                if (c.length > 4 && c[0].endsWith(".bin") && c[3].matches("[0-9a-f]{16}"))
                    want.putIfAbsent(c[3], c[0].length() >= 2 ? c[0].substring(0, 2) : "??");
            }
        } catch (IOException e) {
            out.add(MARK + " shader map " + map.getPath() + " could not be read: " + e.getMessage());
            return;
        }
        TreeSet<String> missing = new TreeSet<>(want.keySet());
        missing.removeAll(libKeys);
        long extra = libKeys.stream().filter(k -> !want.containsKey(k)).count();
        Map<String, Long> byStage = new TreeMap<>();
        for (String k : missing) byStage.merge(want.get(k), 1L, Long::sum);
        StringBuilder stages = new StringBuilder();
        for (Map.Entry<String, Long> en : byStage.entrySet())
            stages.append(stages.length() == 0 ? "" : " ").append(en.getKey()).append('=').append(en.getValue());
        out.add(MARK + " not-built by identity: shader_map keys=" + want.size() + " library entries=" + libKeys.size()
                + " missing=" + missing.size() + (missing.isEmpty() ? "" : " by_stage " + stages)
                + " library_keys_not_in_map=" + extra
                + " (missing = in the map, not in the played library; the census failure groups above give their reasons)");
        int n = 0;
        for (String k : missing) {
            if (n++ >= MAX_FAILED) break;
            out.add(MARK + " not-built " + n + "/" + missing.size() + ": " + k + " stage=" + want.get(k));
        }
        if (missing.size() > MAX_FAILED)
            out.add(MARK + " " + (missing.size() - MAX_FAILED) + " further not-built keys not named at the " + MAX_FAILED + "-key cap");
    }
}
