"""The clean generated profile [re4-clean-v1]: the public table-less profile, game.py's empty display-version sentinel and
DM_GAMES_FIRST selection, the Gradle gate/signing wiring, and the launcher's JVM test (GeneratedProfileJvmTest) on synthetic
files only. No game files, keys, dumps or shipped shader tables. The JVM part is skipped without a JDK; CI has one.

Exact command: python3 dm/tools/tests/test_android_generated_profile.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / 'android/app/src/main/java/dev/nxnative/android'
ONDEVICE = REPO / 'android/app/src/ondevice/java/dev/nxnative/android'
TEST = REPO / 'android/app/src/jvmtest/java/dev/nxnative/android/GeneratedProfileJvmTest.java'
TITLE = '0400569027BF4000'


def profile_line():
    fields = [''] * 35
    fields[0] = TITLE
    fields[1] = 'Resident Evil 4'
    fields[2] = '0'
    fields[3] = 'unknown'
    fields[6] = 'bring-up'
    fields[34] = '131072|main subsdk2 sdk'
    return '\t'.join(fields)


class PublicProfile(unittest.TestCase):
    def test_only_minimal_game_tsv(self):
        folder = REPO / 'dm/games' / TITLE
        self.assertEqual([p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()], ['game.tsv'])
        text = (folder / 'game.tsv').read_text(encoding='utf-8')
        rows = {line.split('\t', 1)[0]: line.split('\t', 1)[1] for line in text.splitlines()
                if line and not line.startswith('#')}
        self.assertEqual(rows['ondevice_profile'], '131072')
        self.assertEqual(rows['modules'], 'main subsdk2 sdk')
        self.assertNotIn('build', rows)
        self.assertIn('[re4-clean-v1]', text)

    def test_header_sentinel_and_build_row_refusal(self):
        with tempfile.TemporaryDirectory(prefix='generated_profile_') as td:
            t = Path(td)
            out = t / 'game_profile.h'
            r = subprocess.run([sys.executable, str(REPO / 'dm/games/game.py'), 'header', TITLE, str(out)],
                               capture_output=True, text=True, errors='replace')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            header = out.read_text(encoding='utf-8')
            self.assertIn('#define DM_GAME_DISPLAY_VERSIONS {NULL, NULL}', header)
            self.assertIn('#define DM_GAME_MODULES {"main", "subsdk2", "sdk"}', header)

            private = t / 'private' / TITLE
            private.mkdir(parents=True)
            (private / 'game.tsv').write_text(
                f'title_id\t{TITLE}\nname\tSynthetic\nondevice_profile\t131072\nmodules\tmain\n'
                'build\tv131072\t1.0.0\tmain=synthetic\n', encoding='utf-8')
            env = dict(os.environ, DM_GAMES_DIR=str(t / 'private'), DM_GAMES_FIRST='1')
            r = subprocess.run([sys.executable, str(REPO / 'dm/games/game.py'), 'header', TITLE, str(t / 'bad.h')],
                               env=env, capture_output=True, text=True, errors='replace')
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('ships no build rows', r.stdout + r.stderr)

    def test_dm_games_first_selects_private_profile(self):
        with tempfile.TemporaryDirectory(prefix='generated_profile_') as td:
            t = Path(td)
            private = t / 'private' / TITLE
            private.mkdir(parents=True)
            (private / 'game.tsv').write_text(
                f'title_id\t{TITLE}\nname\tSynthetic private\nondevice_profile\t131072\nmodules\tmain\n', encoding='utf-8')
            code = (f"import sys; sys.path.insert(0, {str(REPO / 'dm/games')!r}); import game; "
                    f"g = game.load({TITLE!r}); print(g.dir); print(g.get('name'))")
            env = dict(os.environ, DM_GAMES_DIR=str(t / 'private'), DM_GAMES_FIRST='1')
            r = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, errors='replace')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.splitlines(), [str(private.resolve()), 'Synthetic private'])

            env.pop('DM_GAMES_FIRST')
            r = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, errors='replace')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.splitlines()[1], 'Resident Evil 4')

    def test_gradle_gate_unknown_inputs_and_stable_signing(self):
        # The real Gradle configuration runs in CI (it needs the Android SDK and the pack stage); this keeps the
        # clean-route wiring from silently dropping out of the build file.
        gradle = (REPO / 'android/app/build.gradle').read_text(encoding='utf-8')
        for needle in (
            "if (ondeviceVersionsOf(game)) return 'unknown'",
            "a generated (ondevice_profile) profile ships only game.tsv and an optional readiness.tsv",
            "ondevice_profile ships no build rows",
            "fpsOwnOf(g), ondeviceOf(g)]",
            "System.getenv('RE4_SIGN_STORE')",
            "System.getenv('RE4_SIGN_ALIAS')",
            "System.getenv('RE4_SIGN_PASS')",
            "if (re4Signing) re4 {",
        ):
            self.assertIn(needle, gradle)


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'no JDK')
class Launcher(unittest.TestCase):
    def test_jvm(self):
        with tempfile.TemporaryDirectory(prefix='generated_profile_jvm_') as td:
            t = Path(td)
            stub = t / 'BuildConfig.java'
            stub.write_text(
                'package dev.nxnative.android;\n'
                'public final class BuildConfig {\n'
                f'    public static final String NX_PROFILES = {json.dumps(profile_line())};\n'
                '    public static final String NX_DMSH_VK_CHAIN = "aaaaaaaaaaaa";\n'
                '    public static final String NX_DMSH_VK_ABI = "bbbbbbbbbbbb";\n'
                '    public static final String NX_DMSH_VK_ABI_COMPAT = "";\n'
                '    public static final String NX_DMSH_VK_ABI_SAME = "";\n'
                '}\n', encoding='utf-8')
            classes = ('Nx', 'NxGameMeta', 'Nacp', 'Nup', 'Nsp', 'Zstd', 'Pack', 'DumpLayout', 'BuildCheck',
                       'RomfsCheck', 'Profile', 'ShaderLibs', 'PickedPath', 'CopyPlan', 'PackFind', 'GamesFolder', 'Words')
            r = subprocess.run(
                ['javac', '-encoding', 'UTF-8', '-d', str(t / 'classes')]
                + [str(SRC / f'{c}.java') for c in classes]
                + [str(ONDEVICE / 'GeneratedProfile.java'), str(TEST), str(stub)],
                capture_output=True, text=True, errors='replace')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = subprocess.run(
                ['java', '-Dfile.encoding=UTF-8', '-cp', str(t / 'classes'),
                 'dev.nxnative.android.GeneratedProfileJvmTest', str(t / 'run')],
                capture_output=True, text=True, encoding='utf-8', errors='replace')
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
            self.assertRegex(r.stdout, r'^ok \d+')


if __name__ == '__main__':
    unittest.main()
