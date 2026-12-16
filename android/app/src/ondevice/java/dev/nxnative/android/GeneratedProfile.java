package dev.nxnative.android;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * A profile generated only on the player's phone [re4-clean-v1] (game.tsv ondevice_profile, Profile.generated): the APK ships a minimal public
 * game.tsv and no build IDs or shader tables, Prepare's full split derives the tables from the player's own copy, and they are installed here, in
 * app-private storage, for the shader build, the pack step and the run-time shader layer to select through the tools' existing DM_GAMES_DIR +
 * DM_GAMES_FIRST=1 (dm/games/game.py search_dirs).
 * <p>
 * The root is filesDir/generated-profiles/&lt;title&gt;-&lt;version&gt;-&lt;main build hash&gt;/ and holds &lt;title&gt;/ (what DM_GAMES_DIR points
 * at) plus manifest.tsv. The main build hash is a SHA-256 of the module's own build ID, never the ID itself, so a path in a log names no build ID.
 * The public game.tsv is copied byte for byte and never gains build rows: the rewrite key and PackCheck compare against the APK's copy
 * (scripts/pack_android.py build_rows). Tables go in as one staged folder renamed into place, the manifest (title, version, main build hash,
 * split version, public game.tsv hash, measured shader count, a hash of each table; the shader chain constants are information only) written last
 * by atomic rename; a crash anywhere leaves a profile {@link #current} refuses, never half a set taken as whole. A changed tool chain never
 * drops the tables: only an explicit split version (what the split derives, {@link #SPLIT_VERSION}) makes them stale, and even then they stay
 * in place (the previous facts and pairs are kept under prev/ at install, for the shader repair build) while the caller splits again.
 * No Android classes: the JVM test runs it on a desktop JDK.
 */
final class GeneratedProfile {
    static final String MARKER = "[re4-clean-v1]";
    /** The tables shader_split.py writes beside its package (write_outputs: geo_pairs.tsv beside the pair table) */
    static final String[] TABLES = {"shader_map.tsv", "shader_facts.tsv", "shader_pairs.tsv", "pso_pairs.tsv", "geo_pairs.tsv"};
    /**
     * What the split derives, bumped by hand only when a split change changes the tables (never for a translator or library change): 1 the first
     * diagnostic split, 2 the mesh per-primitive PrimitiveId plane (shader_split.py mesh_facts code 141). Tables of an older version are kept,
     * not dropped, and {@link #current} refuses them, so Prepare splits again and the shader build repairs from the older library
     */
    static final int SPLIT_VERSION = 2;
    /** The previous tables install keeps under prev/ (vk_android_build.py's repair: changed facts rows and pair sets) */
    static final String[] PREV_TABLES = {"shader_facts.tsv", "shader_pairs.tsv", "pso_pairs.tsv"};
    private static final String MANIFEST = "manifest.tsv";

    private GeneratedProfile() {}

    /** A main build ID (64 hex digits from a dump, 32 in pack.tsv) as the hash that keys its private profile: the first 16 bytes, lower case, hashed */
    static String mainHash(String main) {
        String id = main == null ? "" : main.trim().toLowerCase(Locale.ROOT);
        if (id.length() > 32) id = id.substring(0, 32);
        return sha256(id.getBytes(StandardCharsets.US_ASCII)).substring(0, 16);
    }

    /** The private root of one title, version and main build hash ({@link #mainHash}); DM_GAMES_DIR points here */
    static File root(File filesDir, String title, long version, String mainHash) {
        return new File(new File(filesDir, "generated-profiles"), title + "-" + version + "-" + mainHash);
    }

    /** The shader chain constants stamped in the manifest as information only (never identity: a tools change alone must not invalidate the tables) */
    static String chain(String dmsh, String vk, String xlate) {
        return "dmsh=" + dmsh + ";vk=" + vk + ";xlate=" + xlate;
    }

    /** A format 1 manifest's chain with its tools digest taken out: the dmsh / vk / xlate information alone */
    private static String chainInfo(String chain) {
        StringBuilder b = new StringBuilder();
        if (chain != null) for (String part : chain.split(";")) {
            if (part.startsWith("dmsh=") || part.startsWith("vk=") || part.startsWith("xlate=")) b.append(b.length() == 0 ? "" : ";").append(part);
        }
        return b.toString();
    }

    /** The modules' own build IDs, in app-private storage only (never job.json beside the dump, never a log line) */
    static void recordIdentity(File root, Map<String, String> buildIds) throws IOException {
        if (!root.isDirectory() && !root.mkdirs()) throw new IOException("cannot make " + root);
        StringBuilder b = new StringBuilder();
        for (Map.Entry<String, String> e : buildIds.entrySet()) b.append(e.getKey()).append('\t').append(e.getValue()).append('\n');
        writeAtomic(new File(root, "identity.tsv"), b.toString().getBytes(StandardCharsets.UTF_8));
    }

    /** The profile folder itself, as dm/games/&lt;title&gt; is laid out */
    static File dir(File root, String title) { return new File(root, title); }

    /**
     * Makes the root ready for a tool run: the APK's public game.tsv in place byte for byte. Tables are never dropped here, valid or not: a
     * format 1 manifest (the tools digest was identity then) whose table hashes verify is migrated to format 2 stamped with split version 1,
     * and stale tables (an older split version, another public profile, damaged) stay for {@link #current} to refuse and the caller to split
     * over, their facts and pairs kept under prev/ by {@link #install}. → true when tables are there but not current, so a split is owed
     */
    static boolean ensurePublic(File root, String title, long version, String mainHash, File publicTsv) throws IOException {
        File dir = dir(root, title);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("cannot make " + dir);
        byte[] want = Files.readAllBytes(publicTsv.toPath());
        Map<String, String> m = manifest(root);
        if (m != null && "1".equals(m.get("format")) && identity(m, title, version, mainHash) && valid(root, title, m)) {
            Map<String, String> hashes = new LinkedHashMap<>();
            for (String t : TABLES) hashes.put(t, m.get("table:" + t));
            writeManifest(root, title, version, mainHash, chainInfo(m.get("chain")), m.get("game_tsv_sha256"),
                    Long.parseLong(m.get("shader_count")), hashes, 1);
        }
        File have = new File(dir, "game.tsv");
        if (!have.isFile() || !Arrays.equals(Files.readAllBytes(have.toPath()), want)) writeAtomic(have, want);
        boolean tables = false;
        for (String t : TABLES) tables |= new File(dir, t).exists();
        return tables && !current(root, title, version, mainHash, publicTsv);
    }

    /** Whether the installed tables are this title, version and main build's, whole by their manifest hashes, of the current split version and public profile */
    static boolean current(File root, String title, long version, String mainHash, File publicTsv) {
        Map<String, String> m = manifest(root);
        return m != null && identity(m, title, version, mainHash) && currentManifest(root, title, publicTsv, m);
    }

    private static boolean identity(Map<String, String> m, String title, long version, String mainHash) {
        return title.equals(m.get("title")) && String.valueOf(version).equals(m.get("version")) && mainHash.equals(m.get("main_build_hash"));
    }

    /** The split version a manifest stamps: format 1 (before the field) is version 1 */
    private static int splitVersion(Map<String, String> m) {
        try {
            return Integer.parseInt(m.getOrDefault("split_version", "1"));
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /** Whether a manifest's tables are whole: a measured count and every table's hash (identity and split version are the caller's) */
    private static boolean valid(File root, String title, Map<String, String> m) {
        try {
            if (!title.equals(m.get("title")) || Long.parseLong(m.getOrDefault("shader_count", "0")) <= 0) return false;
            for (String t : TABLES) {
                File f = new File(dir(root, title), t);
                if (!f.isFile() || !sha256(f).equals(m.get("table:" + t))) return false;
            }
            return true;
        } catch (IOException | RuntimeException e) {
            return false;
        }
    }

    private static boolean currentManifest(File root, String title, File publicTsv, Map<String, String> m) {
        try {
            return "2".equals(m.get("format")) && splitVersion(m) == SPLIT_VERSION && valid(root, title, m)
                    && sha256(Files.readAllBytes(publicTsv.toPath())).equals(m.get("game_tsv_sha256"))
                    && Arrays.equals(Files.readAllBytes(new File(dir(root, title), "game.tsv").toPath()), Files.readAllBytes(publicTsv.toPath()));
        } catch (IOException | RuntimeException e) {
            return false;
        }
    }

    /** The format 2 manifest: identity (title, version, main build hash, public game.tsv hash, table hashes and count, split version) and the chain information alone */
    private static void writeManifest(File root, String title, long version, String mainHash, String chain, String gameTsvSha256,
            long count, Map<String, String> hashes, int splitVersion) throws IOException {
        StringBuilder b = new StringBuilder();
        b.append("format\t2\n").append("title\t").append(title).append('\n').append("version\t").append(version).append('\n')
                .append("main_build_hash\t").append(mainHash).append('\n').append("split_version\t").append(splitVersion).append('\n')
                .append("chain_info\t").append(chain == null ? "" : chain).append('\n')
                .append("game_tsv_sha256\t").append(gameTsvSha256).append('\n').append("shader_count\t").append(count).append('\n');
        for (Map.Entry<String, String> e : hashes.entrySet()) b.append("table:").append(e.getKey()).append('\t').append(e.getValue()).append('\n');
        writeAtomic(new File(root, MANIFEST), b.toString().getBytes(StandardCharsets.UTF_8));
    }

    /** The measured shader count of the installed tables (the manifest's), 0 when none are installed */
    static long shaderCount(File root) {
        Map<String, String> m = manifest(root);
        try {
            return m == null ? 0 : Long.parseLong(m.getOrDefault("shader_count", "0"));
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /** The files the last split left out: its "unreadable: " lines after the log's last "== " header (as PackService.splitSkipped reads them) */
    static List<String> unreadable(File log) {
        List<String> out = new ArrayList<>();
        try {
            for (String l : Files.readAllLines(log.toPath(), StandardCharsets.UTF_8)) {
                if (l.startsWith("== ")) out.clear();
                else if (l.startsWith("unreadable: ")) out.add(l.substring(12).trim());
            }
        } catch (IOException | RuntimeException e) {
            out.add("the split log cannot be read: " + e.getMessage());
        }
        return out;
    }

    /** The shader keys of a shader_map.tsv (column 4 of its package rows, as ShaderLibs.mapKeys) */
    static Set<String> mapKeys(File map) throws IOException {
        Set<String> keys = new LinkedHashSet<>();
        for (String l : Files.readAllLines(map.toPath(), StandardCharsets.UTF_8)) {
            String[] c = l.split("\t", 6);
            if (c.length > 4 && c[0].endsWith(".bin")) keys.add(c[3]);
        }
        return keys;
    }

    /**
     * Installs a complete split's tables as the private profile: a non-empty map and no unreadable file, else an IOException naming why and nothing
     * installed. The new profile is staged beside the old one, synced, renamed into place, and the manifest written last. → the measured shader count
     */
    static long install(File root, String title, long version, String mainHash, String chain, File publicTsv, File split, File splitLog) throws IOException {
        List<String> bad = unreadable(splitLog);
        if (!bad.isEmpty()) throw new IOException("the split could not read " + bad.size() + " file(s) of your copy (first: " + bad.get(0) + "), so its shader tables are not installed");
        for (String t : TABLES) if (!new File(split, t).isFile()) throw new IOException("the split wrote no " + t + ", so its shader tables are not installed");
        long count = mapKeys(new File(split, "shader_map.tsv")).size();
        if (count <= 0) throw new IOException("the split found no shader in your copy, so its shader tables are not installed");
        byte[] tsv = Files.readAllBytes(publicTsv.toPath());
        File staged = new File(root, ".new-" + title), old = new File(root, ".old-" + title), dir = dir(root, title);
        deleteTree(staged);
        if (!staged.mkdirs()) throw new IOException("cannot make " + staged);
        Map<String, String> hashes = new LinkedHashMap<>();
        try {
            writeSynced(new File(staged, "game.tsv"), tsv);
            for (String t : TABLES) {
                copySynced(new File(split, t), new File(staged, t));
                hashes.put(t, sha256(new File(staged, t)));
            }
        } catch (IOException e) {
            deleteTree(staged);
            throw e;
        }
        // The previous whole tables' facts and pairs, kept under prev/ for the repair build (its changed rows and pair sets against these). An
        // older split version's are the ones that matter: a second split of the current version does not overwrite them
        Map<String, String> before = manifest(root);
        if (before != null && identity(before, title, version, mainHash) && valid(root, title, before)
                && (splitVersion(before) != SPLIT_VERSION || !new File(root, "prev").isDirectory())) {
            File prevNew = new File(root, ".prev-new"), prev = new File(root, "prev");
            deleteTree(prevNew);
            if (!prevNew.mkdirs()) throw new IOException("cannot make " + prevNew);
            for (String t : PREV_TABLES) copySynced(new File(dir, t), new File(prevNew, t));
            deleteTree(prev);
            if (!prevNew.renameTo(prev)) throw new IOException("cannot move the previous generated tables into place: " + prev);
        }
        deleteTree(old);
        new File(root, MANIFEST).delete();   // no manifest while the folder moves: a crash here is refused, not half taken
        if (dir.exists() && !dir.renameTo(old)) { deleteTree(staged); throw new IOException("cannot move the old generated profile aside: " + dir); }
        if (!staged.renameTo(dir)) {
            if (old.exists()) old.renameTo(dir);
            throw new IOException("cannot move the generated profile into place: " + dir);
        }
        deleteTree(old);
        writeManifest(root, title, version, mainHash, chainInfo(chain), sha256(tsv), count, hashes, SPLIT_VERSION);
        return count;
    }

    /** The previous tables {@link #install} kept (prev/), null when there are none whole */
    static File prevTables(File root) {
        File prev = new File(root, "prev");
        for (String t : PREV_TABLES) if (!new File(prev, t).isFile()) return null;
        return prev;
    }

    /** What the diagnostic shader build made, kept privately beside the tables (the job's library folder goes when the job is done) */
    static void recordDiagnostic(File root, long failed, long total) throws IOException {
        writeAtomic(new File(root, "diagnostic.tsv"), ("failed\t" + failed + "\ntotal\t" + total + "\n").getBytes(StandardCharsets.UTF_8));
    }

    /** The private diagnostic result {failed, total}, {0, 0} when none was recorded */
    static long[] diagnostic(File root) {
        try {
            long failed = 0, total = 0;
            for (String l : Files.readAllLines(new File(root, "diagnostic.tsv").toPath(), StandardCharsets.UTF_8)) {
                String[] c = l.split("\t", 2);
                if (c.length != 2) continue;
                if (c[0].equals("failed")) failed = Long.parseLong(c[1].trim());
                if (c[0].equals("total")) total = Long.parseLong(c[1].trim());
            }
            return total > 0 ? new long[] {failed, total} : new long[] {0, 0};
        } catch (IOException | RuntimeException e) {
            return new long[] {0, 0};
        }
    }

    /**
     * {failed, total, ok} of a shader build's _vk_build.json (vk_android_build.py: one {"key", "st", "err"} row a shader), without naming a key.
     * A missing or unreadable status file is an IOException: a diagnostic library is never assumed whole
     */
    static long[] shaderCounts(File vkBuildJson) throws IOException {
        if (!vkBuildJson.isFile()) throw new IOException("the shader build wrote no " + vkBuildJson.getName() + ", so its failed count is unknown");
        String text = new String(Files.readAllBytes(vkBuildJson.toPath()), StandardCharsets.UTF_8);
        Matcher m = Pattern.compile(", \"st\": \"([^\"]+)\", \"err\":").matcher(text);
        long total = 0, ok = 0;
        while (m.find()) { total++; if ("ok".equals(m.group(1))) ok++; }
        if (total <= 0) throw new IOException("the shader build's " + vkBuildJson.getName() + " names no shader, so its failed count is unknown");
        return new long[] {total - ok, total, ok};
    }

    /**
     * The one current generated profile of a title in app storage, null when there is none or more than one (the caller then needs the pack's own
     * version and main build to name it: LayerService). For a shader layer whose folder is not in its pack
     */
    static File findCurrent(File filesDir, String title, File publicTsv) {
        File[] roots = new File(filesDir, "generated-profiles").listFiles(f -> f.isDirectory() && f.getName().startsWith(title + "-"));
        File found = null;
        if (roots != null) for (File r : roots) {
            Map<String, String> m = manifest(r);
            if (m == null || !currentManifest(r, title, publicTsv, m)) continue;
            if (found != null) return null;
            found = r;
        }
        return found;
    }

    private static Map<String, String> manifest(File root) {
        File f = new File(root, MANIFEST);
        if (!f.isFile()) return null;
        Map<String, String> out = new LinkedHashMap<>();
        try {
            for (String l : Files.readAllLines(f.toPath(), StandardCharsets.UTF_8)) {
                int t = l.indexOf('\t');
                if (t > 0) out.put(l.substring(0, t), l.substring(t + 1).trim());
            }
        } catch (IOException e) {
            return null;
        }
        return out;
    }

    static void deleteTree(File f) {
        File[] kids = Files.isSymbolicLink(f.toPath()) ? null : f.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }

    private static void writeAtomic(File f, byte[] bytes) throws IOException {
        File tmp = new File(f.getParentFile(), f.getName() + ".tmp");
        writeSynced(tmp, bytes);
        try {
            Files.move(tmp.toPath(), f.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(tmp.toPath(), f.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static void writeSynced(File f, byte[] bytes) throws IOException {
        try (FileOutputStream out = new FileOutputStream(f)) {
            out.write(bytes);
            out.getFD().sync();
        }
    }

    private static void copySynced(File src, File dst) throws IOException {
        try (InputStream in = new FileInputStream(src); FileOutputStream out = new FileOutputStream(dst)) {
            byte[] buf = new byte[1 << 16];
            for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            out.getFD().sync();
        }
    }

    static String sha256(byte[] bytes) {
        try {
            return hex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String sha256(File f) throws IOException {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[1 << 16];
            try (InputStream in = new FileInputStream(f)) {
                for (int n; (n = in.read(buf)) > 0; ) md.update(buf, 0, n);
            }
            return hex(md.digest());
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String hex(byte[] d) {
        StringBuilder b = new StringBuilder();
        for (byte x : d) b.append(String.format(Locale.ROOT, "%02x", x & 0xff));
        return b.toString();
    }
}
