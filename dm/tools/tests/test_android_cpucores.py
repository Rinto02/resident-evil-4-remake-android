"""The Android app's worker count for the shaders step (CpuCores.java, android/app/src/ondevice; PackService sets DMSH_VK_PROCS to it): the big and mid cores, those
whose highest clock is at least 0.75 of the fastest core's, at most 4; without clocks the cores less two. Skipped without a JDK."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / 'android/app/src/ondevice/java/dev/nxnative/android/CpuCores.java'
TEST = REPO / 'android/app/src/jvmtest/java/dev/nxnative/android/CpuCoresJvmTest.java'
SERVICE = REPO / 'android/app/src/ondevice/java/dev/nxnative/android/PackService.java'


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'no JDK')
class Workers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='cpucores_'))
        subprocess.run(['javac', '-d', str(cls.tmp / 'classes'), str(SRC), str(TEST)], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def java(self, *args):
        r = subprocess.run(['java', '-cp', str(self.tmp / 'classes'), 'dev.nxnative.android.CpuCoresJvmTest', *map(str, args)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return dict(l.split(' ', 1) for l in r.stdout.splitlines())

    def workers(self, cores, *khz): return int(self.java('-', cores, *khz)['workers'])

    def test_every_core(self):   # [re4-fast-repair-v1] all cores work a repair, little ones included
        self.assertEqual(self.workers(8, 3532800, 3532800, 3532800, 3532800, 3532800, 3532800, 4473600, 4473600), 8)   # 6 + 2 (8 Elite): every core
        self.assertEqual(self.workers(8, 2016000, 2016000, 2016000, 2803200, 2803200, 2803200, 2803200, 3302400), 8)   # 3 little, 4 mid, 1 big: every core
        self.assertEqual(self.workers(8, 2000000, 2000000, 2000000, 2000000, 2400000, 2400000, 2400000, 2900000), 8)   # 4 little, 3 mid, 1 big: every core
        self.assertEqual(self.workers(8, 1800000, 1800000, 1800000, 1800000, 2000000, 2000000, 2000000, 2900000), 8)
        self.assertEqual(self.workers(4, 1000000, 1000000, 1000000, 2000000), 4)

    def test_without_clusters(self):
        self.assertEqual(self.workers(8, *[2000000] * 8), 8)   # one clock: every core
        self.assertEqual(self.workers(8, *[0] * 8), 8)   # unknown clocks: every core
        self.assertEqual(self.workers(3, 0, 0, 0), 3)
        self.assertEqual(self.workers(2, 1, 1), 2)

    def test_reads_cpufreq(self):
        d = self.tmp / 'cpu'
        for i, f in enumerate([1800000, 1800000, 2400000, None, 3000000, 3000000]):   # 0.6 little, 0.8 mid
            (d / f'cpu{i}/cpufreq').mkdir(parents=True)
            if f: (d / f'cpu{i}/cpufreq/cpuinfo_max_freq').write_text(f'{f}\n')
        got = self.java(d, 6)
        self.assertEqual(got['clocks'], '1800000,1800000,2400000,0,3000000,3000000')
        self.assertEqual(got['workers'], '6')

    def test_service_sets_it(self):
        self.assertIn('PackEngine.setenv("DMSH_VK_PROCS", String.valueOf(PackPolicy.workers(CpuCores.shaderWorkers(), thermal)))', SERVICE.read_text())


if __name__ == '__main__':
    unittest.main()
