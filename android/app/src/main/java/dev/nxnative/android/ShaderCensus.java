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

/**
 * [re4-census-v1] The last Prepare shaders step's census, embedded in the game's own log at Play so one returned log settles what a separate
 * shaders.log used to be asked for: the filtered lines of the last run in shaders.log (the [re4-diag-v2] census with its failure groups,
 * [re4-storage-v1] / [re4-repair-v1] lines, the [RED] level examples naming a failed shader and its reason, [retry] lines, and the summary
 * counts), the played library's no-slot SBUF count read from its binding table (kind SBUF with BF_NOSLOT, dmsh_abi_vk.h; the shaders whose
 * storage slot was not decoded at translation, counted by stage), and the shaders the library lacks against the profile's shader_map.tsv
 * (key and stage: the not-built set by identity, which the census only groups). Read-only and bounded; every failure is a line, never an
 * exception, and the caller runs it off the Play path. No Android classes: ShaderCensusJvmTest runs it on the JVM
 * (dm/tools/tests/test_android_shader_census.py).
 */
final class ShaderCensus {
    static final String MARK = "[re4-census-v1]";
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
        List<String> out = new ArrayList<>();
        try {
            logLines(out, shadersLog, logSource);
        } catch (Throwable e) {
            out.add(MARK + " shaders.log census could not be read (" + e + "); Play is not blocked by this");
        }
        Set<String> libKeys = new HashSet<>();
        try {
            libraryLines(out, library, libKeys);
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

    // ---- the played library: no-slot SBUF shaders/bindings by stage, and its keys ----

    private static long u32(byte[] h, int o) { return (h[o] & 0xffL) | (h[o + 1] & 0xffL) << 8 | (h[o + 2] & 0xffL) << 16 | (h[o + 3] & 0xffL) << 24; }
    private static long u64(byte[] h, int o) { return u32(h, o) | u32(h, o + 4) << 32; }

    private static void libraryLines(List<String> out, File lib, Set<String> libKeys) {
        if (lib == null || !lib.isFile()) {
            out.add(MARK + " no played shader library file: its no-slot count is unknown");
            return;
        }
        byte[] h = new byte[128];
        try (RandomAccessFile f = new RandomAccessFile(lib, "r")) {
            if (f.length() < h.length) throw new IOException("shorter than the library header");
            f.readFully(h);
            if ((int) u32(h, 0) != MAGIC || u32(h, 4) != 1) throw new IOException("not a dmsh_vk library this app reads");
            long entries = u32(h, 72), entryOff = u32(h, 76), binds = u32(h, 80), bindOff = u32(h, 84);
            long size = f.length();
            if (entries > 2_000_000 || binds > 20_000_000 || entryOff + entries * 64 > size || bindOff + binds * 24 > size)
                throw new IOException("library tables out of the file (entries=" + entries + " bindings=" + binds + ")");
            // The binding table once: which binding indexes are a no-slot SBUF, and which are no-slot at all
            boolean[] sbufNoslot = new boolean[(int) binds], anyNoslot = new boolean[(int) binds];
            long sbufBinds = 0, anyBinds = 0;
            f.seek(bindOff);
            byte[] chunk = new byte[24 * 8192];
            for (long done = 0; done < binds;) {
                int n = (int) Math.min(8192, binds - done);
                f.readFully(chunk, 0, n * 24);
                for (int i = 0; i < n; i++) {
                    int kind = chunk[i * 24] & 0xff, flags = chunk[i * 24 + 5] & 0xff;
                    if ((flags & BF_NOSLOT) == 0) continue;
                    anyNoslot[(int) (done + i)] = true;
                    anyBinds++;
                    if (kind == KIND_SBUF) { sbufNoslot[(int) (done + i)] = true; sbufBinds++; }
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
                    libKeys.add(String.format(Locale.ROOT, "%016x", u64(e, o)));
                    int stage = e[o + 16] & 0xff;
                    long b0 = u32(e, o + 24);
                    int bc = (e[o + 28] & 0xff) | (e[o + 29] & 0xff) << 8;
                    boolean s = false, a = false;
                    for (long j = b0; j < b0 + bc && j < binds; j++) {
                        if (sbufNoslot[(int) j]) s = true;
                        if (anyNoslot[(int) j]) a = true;
                    }
                    if (s) {
                        sbufShaders++;
                        byStage.merge(stage < STAGE.length ? STAGE[stage] : "stage" + stage, 1L, Long::sum);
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
        } catch (IOException e) {
            out.add(MARK + " played library " + lib.getPath() + " could not be counted: " + e.getMessage());
        }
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
