#!/usr/bin/env python3
"""Clean-tree / APK gate for the RE4 diagnostic. Usage: audit_clean.py [apk]"""
import io, re, sys, zipfile
from pathlib import Path
R=Path(__file__).resolve().parents[1]; T="0400569027BF4000"
bad=[]
games=sorted(p.name for p in (R/"dm/games").iterdir() if p.is_dir() and p.name!="__pycache__")
if games!=[T]: bad.append(f"dm/games folders {games}")
prof=sorted(p.relative_to(R/f"dm/games/{T}").as_posix() for p in (R/f"dm/games/{T}").rglob("*") if p.is_file())
if prof!=["game.tsv"]: bad.append(f"profile files {prof}")
forbidden=re.compile(r"(?i)(^|/)(prod\.keys|title\.keys|lossless\.dll|dmsh_vk\.lib|shader_(map|facts|pairs|seen|first|optional)\.tsv|vk_delta\.tsv|vk_prewarm[^/]*\.(bin|tsv))$|\.(nsp|xci|nca|apk|jks|keystore|p12)$|turnip[^/]*\.(zip|so)$")
# Synthetic fuzz corpora are tiny malformed fixtures, not game files; everything else with game extensions fails.
for p in R.rglob("*"):
    if ".git" in p.parts or not p.is_file() or "android/app/build" in p.as_posix() or "android/app/out" in p.as_posix(): continue
    rel=p.relative_to(R).as_posix()
    if forbidden.search(rel): bad.append(rel)
    if p.suffix.lower() in {".nso",".pak"} and not rel.startswith("dm/tools/fuzz/corpus/"): bad.append(rel)
if len(sys.argv)>1:
    z=zipfile.ZipFile(sys.argv[1]); names=z.namelist()
    for n in names:
        if forbidden.search(n) or n.lower().endswith((".nso",".pak",".nsp",".xci")): bad.append("APK:"+n)
    need=[f"lib/arm64-v8a/libnxhost_{T}.so",f"lib/arm64-v8a/libnxlaunch_{T}.so","lib/arm64-v8a/libpython3.14.so","lib/arm64-v8a/libnxpack.so","lib/arm64-v8a/libzbicdec.so","lib/arm64-v8a/libcra.so","lib/arm64-v8a/libdmsh_xlate.so","lib/arm64-v8a/libSPIRV-Tools-shared.so","assets/pack/tools.zip","assets/pack/python.zip"]
    for n in need:
        if n not in names: bad.append("APK missing "+n)
    abis={n.split("/")[1] for n in names if n.startswith("lib/") and n.count("/")>=2}
    if abis!={"arm64-v8a"}: bad.append(f"APK ABIs {abis}")
    tz=zipfile.ZipFile(io.BytesIO(z.read("assets/pack/tools.zip"))); tn=tz.namelist()
    gp=sorted(n for n in tn if not n.endswith("/") and re.match(r"dm/games/[0-9A-F]{16}/",n))
    if gp!=[f"dm/games/{T}/game.tsv"]: bad.append(f"tools.zip profiles {gp}")
    for n in tn:
        if forbidden.search(n): bad.append("tools.zip:"+n)
    spv=tz.read("dm/gfx/tools/vk_android_spv.py").decode()
    if "PerVertexKHR" not in spv or "per_vertex_inputs" not in spv: bad.append("tools.zip barycentric tool missing")
    dex=b"".join(z.read(n) for n in names if re.match(r"classes\d*\.dex$",n))
    if b"[re4-clean-v1]" not in dex: bad.append("dex re4-clean-v1 marker missing")
    if T.encode() not in dex: bad.append("dex title missing")
    print(f"APK entries={len(names)} tools entries={len(tn)} profile={gp}")
if bad:
    print("CLEAN GATE FAILED:"); [print(" ",x) for x in bad]; sys.exit(1)
print("clean gate OK: one table-less RE4 profile, no game/keys/tables/drivers")
