"""The Prepare census embedded in the game's log at Play ([re4-census-v1], ShaderCensus.java with
android/app/src/jvmtest's ShaderCensusJvmTest): only the last shaders.log run's filtered lines (the census
failure groups, the repair verdict, failed examples), the played library's no-slot SBUF count by stage read
from its binding table, and the not-built shaders by key and stage (shader_map.tsv minus the library).
Missing or damaged inputs are named lines, never a blocked Play. Also a source check that GameActivity
starts it in the background for a generated profile and notes through Native.note. Skipped without a JDK."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / 'android/app/src/main/java/dev/nxnative/android/ShaderCensus.java'
TEST = REPO / 'android/app/src/jvmtest/java/dev/nxnative/android/ShaderCensusJvmTest.java'
ACT = REPO / 'android/app/src/main/java/dev/nxnative/android/GameActivity.java'


class ShaderCensusJvm(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'no JDK')
    def test_census(self):
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(['javac', '-Xlint:all', '-Werror', '-encoding', 'UTF-8', '-d', t, str(SRC), str(TEST)],
                           check=True, capture_output=True, text=True)
            r = subprocess.run(['java', '-cp', t, 'dev.nxnative.android.ShaderCensusJvmTest'],
                               capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('ShaderCensusJvmTest ok', r.stdout)

    def test_play_wiring_never_blocks(self):
        s = ACT.read_text()
        self.assertIn('censusNote(id, game, packDir, hostLib)', s)
        body = s[s.index('private void censusNote'):s.index('private void start()')]
        self.assertIn('prof.generated()', body, 'only a generated profile embeds its Prepare census')
        self.assertIn('DumpCheck.workOf(game, id)', body)
        self.assertIn('Job.remembered(this)', body)
        self.assertIn('new Thread(', body, 'the census reads off the Play path')
        self.assertIn('Native.note(l)', body)
        self.assertNotIn('.join()', body, 'Play never waits for the census')


if __name__ == '__main__':
    unittest.main()
