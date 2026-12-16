package dev.nxnative.android;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The clean generated profile [re4-clean-v1] on the JVM, synthetic files only: the appended NX_PROFILES field, version-only dump acceptance and
 * refusals, NPDM facts, the private profile's byte identity, atomic table install, format 2 manifest, format 1 migration, split-version staleness with the tables kept, prev/ tables and diagnostic shader counts.
 * Run by dm/tools/tests/test_android_generated_profile.py. No game files, keys or shipped shader tables.
 */
public final class GeneratedProfileJvmTest {
    private static final String TITLE = "0400569027BF4000";
    private static int checks;

    private static void check(boolean ok, String what) {
        checks++;
        if (!ok) throw new AssertionError(what);
    }

    private static void le32(byte[] b, int off, long v) {
        for (int i = 0; i < 4; i++) b[off + i] = (byte) (v >>> (8 * i));
    }

    private static byte[] npdm() {
        byte[] b = new byte[0x140];
        System.arraycopy("META".getBytes(StandardCharsets.US_ASCII), 0, b, 0, 4);
        le32(b, 0x14, 0x1400000L);
        le32(b, 0x70, 0x80);
        System.arraycopy("ACI0".getBytes(StandardCharsets.US_ASCII), 0, b, 0x80, 4);
        long id = 0x0400569027BF4000L;
        for (int i = 0; i < 8; i++) b[0x90 + i] = (byte) (id >>> (8 * i));
        le32(b, 0x80 + 0x30, 0x40);       // kernel capabilities, relative to ACI0
        le32(b, 0x80 + 0x34, 4);
        le32(b, 0x80 + 0x40, 0x03010007L); // thread word: cores 1..3
        return b;
    }

    private static byte[] nso(int seed) {
        byte[] b = new byte[0x60];
        System.arraycopy("NSO0".getBytes(StandardCharsets.US_ASCII), 0, b, 0, 4);
        for (int i = 0x40; i < 0x60; i++) b[i] = (byte) (seed + i);
        return b;
    }

    private static File dump(File scratch, String name, long version, boolean subsdk2) throws IOException {
        File root = new File(scratch, name);
        File exefs = new File(root, "updates/" + version + "/exefs");
        File romfs = new File(root, "updates/" + version + "/romfs");
        exefs.mkdirs();
        romfs.mkdirs();
        Files.write(new File(exefs, "main.npdm").toPath(), npdm());
        Files.write(new File(exefs, "main").toPath(), nso(3));
        if (subsdk2) Files.write(new File(exefs, "subsdk2").toPath(), nso(40));
        Files.write(new File(exefs, "sdk").toPath(), nso(80));
        Files.writeString(new File(romfs, "synthetic.txt").toPath(), "synthetic\n", StandardCharsets.UTF_8);
        return root;
    }

    private static void writeSplit(File split, String map) throws IOException {
        split.mkdirs();
        Files.writeString(new File(split, "shader_map.tsv").toPath(), map, StandardCharsets.UTF_8);
        for (String t : GeneratedProfile.TABLES) {
            if (!t.equals("shader_map.tsv")) Files.writeString(new File(split, t).toPath(), "# synthetic " + t + "\n", StandardCharsets.UTF_8);
        }
    }

    private static boolean throwsIo(Throwing run) {
        try {
            run.run();
            return false;
        } catch (IOException e) {
            return true;
        }
    }

    private interface Throwing { void run() throws IOException; }

    public static void main(String[] args) throws Exception {
        File scratch = new File(args[0]);
        scratch.mkdirs();

        Profile prof = Profile.of(TITLE);
        check(prof != null && prof.generated(), "generated field parsed");
        check(prof.shaderTotal == 0 && "unknown".equals(prof.shaderInputs), "unknown inputs, no shipped total");
        check(prof.ondeviceVersions.equals(List.of(131072L)), "accepted version");
        check(prof.ondeviceModules.equals(List.of("main", "subsdk2", "sdk")), "named modules");
        check(prof.supported().contains("131072") && prof.supported().contains("generated on device"), "supported text");
        List<Profile> old = Profile.parse("0400000000001000\tOld\t3\tabcdef012345\t0 main=aa");
        check(old.size() == 1 && !old.get(0).generated(), "older NX_PROFILES line stays ordinary");

        DumpLayout.Found found = DumpLayout.find(dump(scratch, "good", 131072, true), true);
        check(found.error == null && found.generated && found.version == 131072, "version-only acceptance: " + found.error);
        check(found.buildIds.keySet().equals(new java.util.LinkedHashSet<>(List.of("main", "subsdk2", "sdk"))), "own module IDs recorded in memory");
        check(found.npdmSysResource == 0x1400000L && found.npdmCoreMask == 14, "NPDM sys resource and core mask");
        DumpLayout.Found wrong = DumpLayout.find(dump(scratch, "wrong", 65536, true), true);
        check(wrong.error != null && wrong.error.contains("no other version is silently accepted") && !wrong.otherBuild, "wrong version refused, Try anyway does not widen");
        DumpLayout.Found missing = DumpLayout.find(dump(scratch, "missing", 131072, false), true);
        check(missing.error != null && missing.error.contains("subsdk2"), "missing module named");
        check(ShaderLibs.importProblem(null, 0, TITLE, "aaaaaaaaaaaa", "bbbbbbbbbbbb", "", "unknown").contains("cannot be imported"), "import refused");

        File publicTsv = new File(scratch, "public-game.tsv");
        byte[] publicBytes = ("title_id\t" + TITLE + "\nondevice_profile\t131072\nmodules\tmain subsdk2 sdk\n").getBytes(StandardCharsets.UTF_8);
        Files.write(publicTsv.toPath(), publicBytes);
        String hash = GeneratedProfile.mainHash(found.buildIds.get("main"));
        check(hash.equals(GeneratedProfile.mainHash(found.buildIds.get("main").substring(0, 32))), "dump and pack main IDs key one profile");
        File files = new File(scratch, "files");
        File root = GeneratedProfile.root(files, TITLE, 131072, hash);
        String chain = GeneratedProfile.chain("a", "b", "c");
        check(chain.equals("dmsh=a;vk=b;xlate=c"), "chain information only, no tools digest");
        check(!GeneratedProfile.ensurePublic(root, TITLE, 131072, hash, publicTsv), "fresh public profile is not stale");
        check(Arrays.equals(Files.readAllBytes(new File(GeneratedProfile.dir(root, TITLE), "game.tsv").toPath()), publicBytes), "public game.tsv byte-for-byte");
        Map<String, String> ids = new LinkedHashMap<>(found.buildIds);
        GeneratedProfile.recordIdentity(root, ids);
        check(new File(root, "identity.tsv").isFile(), "app-private identity");

        File split = new File(scratch, "split");
        writeSplit(split, "# synthetic\na.bin\t0\t0\tkey-one\textra\nb.bin\t0\t0\tkey-two\textra\n");
        File log = new File(scratch, "split.log");
        Files.writeString(log.toPath(), "== synthetic split\nok\n", StandardCharsets.UTF_8);
        check(GeneratedProfile.install(root, TITLE, 131072, hash, chain, publicTsv, split, log) == 2, "measured shader count");
        check(GeneratedProfile.current(root, TITLE, 131072, hash, publicTsv), "manifest current");
        check(GeneratedProfile.shaderCount(root) == 2, "manifest count");
        check(root.equals(GeneratedProfile.findCurrent(files, TITLE, publicTsv)), "one current layer profile");
        String manifest = Files.readString(new File(root, "manifest.tsv").toPath(), StandardCharsets.UTF_8);
        check(manifest.contains("format\t2\n") && manifest.contains("split_version\t" + GeneratedProfile.SPLIT_VERSION + "\n")
                && manifest.contains("chain_info\tdmsh=a;vk=b;xlate=c\n") && !manifest.contains("tools="), "format 2 identity, chain information only");
        check(!GeneratedProfile.ensurePublic(root, TITLE, 131072, hash, publicTsv), "a tools change alone is not stale: no chain in the identity");

        Files.writeString(new File(GeneratedProfile.dir(root, TITLE), "shader_facts.tsv").toPath(), "tampered\n", StandardCharsets.UTF_8);
        check(!GeneratedProfile.current(root, TITLE, 131072, hash, publicTsv), "table tamper refused");
        check(GeneratedProfile.ensurePublic(root, TITLE, 131072, hash, publicTsv)
                && new File(GeneratedProfile.dir(root, TITLE), "shader_map.tsv").isFile(), "damaged tables kept, not dropped, a split owed");
        GeneratedProfile.install(root, TITLE, 131072, hash, chain, publicTsv, split, log);

        // A format 1 manifest as the first diagnostic wrote it (the tools digest was identity): migrated in place when its hashes verify,
        // stamped split version 1, tables kept and refused as stale until the split runs again
        String v2 = Files.readString(new File(root, "manifest.tsv").toPath(), StandardCharsets.UTF_8);
        String v1 = v2.replace("format\t2\n", "format\t1\n").replaceAll("split_version\t\\d+\n", "")
                .replace("chain_info\tdmsh=a;vk=b;xlate=c\n", "chain\ttools=synthetic-digest;dmsh=a;vk=b;xlate=c\n");
        Files.writeString(new File(root, "manifest.tsv").toPath(), v1, StandardCharsets.UTF_8);
        check(GeneratedProfile.ensurePublic(root, TITLE, 131072, hash, publicTsv), "format 1 tables are stale, a split is owed");
        String migrated = Files.readString(new File(root, "manifest.tsv").toPath(), StandardCharsets.UTF_8);
        check(migrated.contains("format\t2\n") && migrated.contains("split_version\t1\n")
                && migrated.contains("chain_info\tdmsh=a;vk=b;xlate=c\n") && !migrated.contains("tools="), "format 1 migrated, tools digest gone");
        check(!GeneratedProfile.current(root, TITLE, 131072, hash, publicTsv)
                && new File(GeneratedProfile.dir(root, TITLE), "shader_map.tsv").isFile()
                && GeneratedProfile.findCurrent(files, TITLE, publicTsv) == null, "stale split refused by the layer, tables kept");

        Files.writeString(new File(split, "shader_facts.tsv").toPath(), "# synthetic changed facts\n", StandardCharsets.UTF_8);
        GeneratedProfile.install(root, TITLE, 131072, hash, GeneratedProfile.chain("d", "e", "f"), publicTsv, split, log);
        check(GeneratedProfile.current(root, TITLE, 131072, hash, publicTsv), "the new split is current under another chain");
        File prev = GeneratedProfile.prevTables(root);
        check(prev != null && Files.readString(new File(prev, "shader_facts.tsv").toPath(), StandardCharsets.UTF_8).equals("# synthetic shader_facts.tsv\n")
                && new File(prev, "shader_pairs.tsv").isFile() && new File(prev, "pso_pairs.tsv").isFile(), "previous facts and pairs kept under prev/");
        Files.writeString(new File(split, "shader_facts.tsv").toPath(), "# synthetic third facts\n", StandardCharsets.UTF_8);
        GeneratedProfile.install(root, TITLE, 131072, hash, chain, publicTsv, split, log);
        check(Files.readString(new File(prev, "shader_facts.tsv").toPath(), StandardCharsets.UTF_8).equals("# synthetic shader_facts.tsv\n"),
                "a second split of the current version keeps the older prev/");

        Files.writeString(log.toPath(), "== synthetic split\nunreadable: synthetic.bin: synthetic reason\n", StandardCharsets.UTF_8);
        check(throwsIo(() -> GeneratedProfile.install(root, TITLE, 131072, hash, chain, publicTsv, split, log)), "unreadable split refused");
        Files.writeString(log.toPath(), "== synthetic split\nok\n", StandardCharsets.UTF_8);
        writeSplit(split, "# no shaders\n");
        check(throwsIo(() -> GeneratedProfile.install(root, TITLE, 131072, hash, chain, publicTsv, split, log)), "empty map refused");

        File vk = new File(scratch, "_vk_build.json");
        Files.writeString(vk.toPath(), "[{\"key\": \"a\", \"st\": \"ok\", \"err\": \"\"}, {\"key\": \"b\", \"st\": \"failed\", \"err\": \"synthetic\"}]", StandardCharsets.UTF_8);
        long[] counts = GeneratedProfile.shaderCounts(vk);
        check(counts[0] == 1 && counts[1] == 2 && counts[2] == 1, "diagnostic failed/total/ok");
        GeneratedProfile.recordDiagnostic(root, counts[0], counts[1]);
        check(Arrays.equals(GeneratedProfile.diagnostic(root), new long[] {1, 2}), "diagnostic readback");
        check(throwsIo(() -> GeneratedProfile.shaderCounts(new File(scratch, "absent.json"))), "missing shader status refused");

        System.out.println("ok " + checks);
    }
}
