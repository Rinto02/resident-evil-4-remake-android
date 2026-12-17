#!/usr/bin/env python3
"""Fail CI if a generated shader-chain header or the translator lock is stale.

This applies the exact predicates the on-device shader build applies before it
translates anything (dm/gfx/tools/vk_android_build.py, the two checks right
after CHAIN/VKV are computed, and dmsh_build.py's chain check), using values
computed by the tools themselves:

  * dmsh_chain.py            -> DMSH_CHAIN must appear in dmsh_chain.h
  * vk_android_build.py --version / --abi
                             -> dmsh_chain_vk.h must define exactly those
                                DMSH_VK_CHAIN / DMSH_VK_ABI values
  * dmsh_chain.py --xlate-source-sha
                             -> dmsh_chain.lock's xlate_source row must match
                                (check_translator refuses the build otherwise)

CI9 shipped a stale dmsh_chain_vk.h: the quarter-guard commit edited
vk_android_build.py (one of the files the Vulkan version hashes) after the
header had been regenerated, so every phone stopped at "Translating shaders"
with exit code 1. Nothing in CI ran the on-device validation. Now it does.

This file is deliberately outside every chain file list, so editing the gate
never moves a chain version.
"""
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / 'dm/gfx/tools'
HEADER = REPO / 'dm/gfx/nvn/dmsh_chain.h'
HEADER_VK = REPO / 'dm/gfx/nvn/dmsh_chain_vk.h'
LOCK = TOOLS / 'dmsh_chain.lock'


def computed(*args):
    r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(f'[RED] {" ".join(map(str, args))} failed: {r.stderr.strip() or r.stdout.strip() or r.returncode}')
    return r.stdout.strip().splitlines()[-1].strip()


def committed_version(name='DMSH_VK_CHAIN'):
    # vk_android_build.py committed_version(), verbatim predicate
    m = re.search(r'#define ' + name + r' "([0-9a-f]+)"', HEADER_VK.read_text()) if HEADER_VK.exists() else None
    return m.group(1) if m else None


def main():
    chain = computed(TOOLS / 'dmsh_chain.py')
    vkv = computed(TOOLS / 'vk_android_build.py', '--version')
    abi = computed(TOOLS / 'vk_android_build.py', '--abi')
    xlate = computed(TOOLS / 'dmsh_chain.py', '--xlate-source-sha')
    bad = []
    if f'"{chain}"' not in HEADER.read_text():
        bad.append(f'{HEADER} does not hold the current chain version {chain}: run dmsh_chain.py --header first')
    if committed_version() != vkv or committed_version('DMSH_VK_ABI') != abi:
        bad.append(f'{HEADER_VK} does not hold the current Vulkan library version {vkv} and ABI {abi} '
                   f'(it holds {committed_version()} / {committed_version("DMSH_VK_ABI")}): '
                   f'run vk_android_build.py --header and commit it')
    lock = dict(l.rstrip('\n').split('\t', 1) for l in LOCK.read_text().splitlines(True)
                if '\t' in l and not l.startswith('#'))
    if lock.get('xlate_source') != xlate:
        bad.append(f'{LOCK} xlate_source is {lock.get("xlate_source")}, the in-repo translator source is {xlate}: '
                   f'regenerate the lock (tool_lock.py --update-lock) and the chain headers')
    for b in bad:
        print('[RED] ' + b)
    if bad:
        return 1
    print(f'chain headers current: DMSH_CHAIN {chain}, DMSH_VK_CHAIN {vkv}, DMSH_VK_ABI {abi}, xlate_source {xlate}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
