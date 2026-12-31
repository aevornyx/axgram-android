"""Install the pinned exteraGram analyzer for AxGram Full. Optional argument: local ZIP."""
from pathlib import Path
import hashlib, io, os, sys, tempfile, urllib.request, zipfile

URL = "https://github.com/exteraSquad/plugins-pysdk-builds/releases/download/sdk-v1.4.6.5-beta-45399332398-1/analyzer.zip"
DIGEST = "7f1b778380abf8b2e83ab8434d3dedc2e742a191b08fc3a9a1ff132aec271a44"
ROOT = Path(__file__).resolve().parents[1] / "src/pluginPreview"
FILES = {
    "arm64-v8a/libextera_analyzer.so": ("jniLibs/arm64-v8a/libextera_analyzer.so","9fa5e25ab9dbbb0d6a1f407709e4c576a607b935cf21ee51580030187cb7834d"),
    "texts.json": ("assets/plugin_analyzer/texts.json","c6138c530ba07a0e85da4d5ea7863539bf9bac2484eab543b220ce281f6bec12"),
}

def prepare(archive=None):
    if archive:
        raw = Path(archive).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=40) as response:
            raw = response.read(6336518)
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unexpected analyzer.zip digest")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name,(dest,digest) in FILES.items():
            data=z.read(name)
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError(name)
            target=ROOT/dest
            if target.is_file() and target.read_bytes()==data:
                print("Verified",name)
                continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
                tmp.write(data)
            try:
                os.replace(tmp.name,target)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            print("Installed",name)

if __name__=="__main__":
    prepare(*sys.argv[1:])
