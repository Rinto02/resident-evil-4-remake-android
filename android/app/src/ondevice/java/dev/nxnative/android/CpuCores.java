package dev.nxnative.android;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/**
 * The shaders step's worker interpreters (vk_android_build.py DMSH_VK_PROCS) [re4-fast-repair-v1]: every core, at most {@link #MAX_WORKERS}.
 * A repair is short, foreground work the player is waiting on (5-minute target): the old big/mid-only cap of 4 workers behind a 2-call translator
 * gate left half an 8-core phone idle while 8,375 shaders took over an hour. Heat still drops a step to one worker (PackPolicy, SEVERE).
 */
final class CpuCores {
    static final double LITTLE = 0.75;
    static final int MAX_WORKERS = 8;   // every core of an 8-core phone; each worker holds a copy of the profile's tables, so no more

    private CpuCores() {}

    /** The workers for available cores in all (maxKhz kept for the caller's clock log; every core works, little ones included) */
    static int shaderWorkers(long[] maxKhz, int available) {
        return Math.max(1, Math.min(MAX_WORKERS, available));
    }

    /** The highest clock of each core of this device, from /sys/devices/system/cpu/cpu<n>/cpufreq/cpuinfo_max_freq (0 where it cannot be read) */
    static long[] maxClocks(File cpuDir, int available) {
        long[] f = new long[available];
        for (int i = 0; i < available; i++) {
            try { f[i] = Long.parseLong(new String(Files.readAllBytes(new File(cpuDir, "cpu" + i + "/cpufreq/cpuinfo_max_freq").toPath()), StandardCharsets.US_ASCII).trim()); }
            catch (Exception e) { f[i] = 0; }
        }
        return f;
    }

    static int shaderWorkers() {
        int n = Runtime.getRuntime().availableProcessors();
        return shaderWorkers(maxClocks(new File("/sys/devices/system/cpu"), n), n);
    }
}
