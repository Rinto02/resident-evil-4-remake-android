# Resident Evil 4 Remake Android — diagnostic

Clean, one-title Android diagnostic based on BananaNative / nxnative. It is **not a proven working port yet**: no Android Prepare completion, boot, gameplay, FPS, or heat claim is made.

- Title `0400569027BF4000`, update `131072` only.
- No game files, keys, firmware, build IDs, shader tables/libraries, saves, custom GPU driver, or `Lossless.dll` are in this repository or APK.
- The minimal public profile is only `dm/games/0400569027BF4000/game.tsv`. Shader tables are generated during Prepare solely on the player's phone from that player's own copy and kept in app-private storage (`[re4-clean-v1]`).
- Android fragment barycentrics / `PerVertexKHR` are wired with loud refusal when the driver lacks `VK_KHR_fragment_shader_barycentric`; LDTRAM is not faked with constants.
- LSFG is disabled in the diagnostic build.

Credits: BananaNative contributors, seedds (nxnative), Swap2-Native contributors, Ryujinx shader translator contributors, and the third-party authors named in `android/NOTICE.md` and the bundled license files. The Android APK as a whole is GPL-3.0-or-later; see `android/NOTICE.md`, `LICENSE`, and third-party notices. Upstream: https://git.eden-emu.dev/Wick3dPhant0m/BananaNative and https://github.com/seedds/nxnative

Builds are made in GitHub Actions (`.github/workflows/re4-android.yml`) with clean-tree and APK gates.
