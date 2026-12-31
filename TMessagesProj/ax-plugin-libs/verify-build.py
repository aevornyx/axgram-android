"""Rebuild the ARM64 AAR without replacing the pinned artifact."""
from pathlib import Path
import os, zipfile, hashlib, subprocess, tempfile
here = Path(__file__).resolve().parent
repo = Path(os.environ["EXTERAGRAM_ROOT"]) / "Tools/maven/com/exteragram/hook"
sdk = Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"
clang = sdk / "ndk/28.2.13676358/toolchains/llvm/prebuilt/windows-x86_64/bin/clang++.exe"
core = repo / "hook-core/1.0.0/hook-core-1.0.0.aar"
ls = repo / "thirdparty/lsplant/6.4-extera.8/lsplant-6.4-extera.8.aar"
shadow = here / "shadowhook.aar"
def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
for p,expected in [(ls,'b0504d776171abf9c414d27a36cddbd6af8e7e8db5c2bec45569d55238910f7b'),
                   (core,'46694b5ccccab3d4f1dd9ec7cb7e585752fe4fdc8ab5434fae515fa0be7a3b3a'),
                   (shadow,'2cad01ff4d59542958775e19f281981a7e84b39670b5fae75905b8511e10c7cd')]:
    if digest(p)!=expected: raise ValueError(p)
# ld.lld.exe and its DLLs come from android-ndk-r29-windows.zip.
with tempfile.TemporaryDirectory(dir=here) as work:
    wd=Path(work)
    for p in (ls,core,shadow):
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if 'arm64' in n and n.endswith(('.a','.so')):
                    (wd/Path(n).name).write_bytes(z.read(n))
    (wd/'init.cpp').write_bytes((here/'init.cpp').read_bytes())
    subprocess.run([clang,'--target=aarch64-linux-android23','--ld-path='+str(here/'ld.lld.exe'),
        '-shared','-fPIC','init.cpp','libexterahook.a','liblsplant.a','libdex_builder_static.a',
        'libshadowhook.so','-llog','-ldl','-landroid','-lz',
        '-Wl,-z,defs,-z,max-page-size=16384,-soname,libexterahook.so','-o','libexterahook.so'],cwd=wd,check=True)
    with zipfile.ZipFile(core) as src,zipfile.ZipFile(here/'ax-core.aar') as pinned:
        for entry in pinned.namelist():
            content=src.read(entry) if entry in src.namelist() else (wd/Path(entry).name).read_bytes()
            if content!=pinned.read(entry): raise ValueError('Mismatch: '+entry)
        print('Rebuilt and verified all',len(pinned.namelist()),'entries')
