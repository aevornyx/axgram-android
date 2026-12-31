"""Validate bundled pure Python wheels without invoking pip, setup.py or installer hooks."""
import base64
import csv
from email.parser import BytesParser
import hashlib
import io
import re
import sys
import zipfile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version
from packaging.specifiers import SpecifierSet


def read_wheel(path, data, remaining, resources=None):
    name, version, _, tags = parse_wheel_filename(path.rsplit("/", 1)[-1])
    if not any(t.abi == "none" and t.platform == "any" and t.interpreter in
               {"py3", "py311", "cp311"} for t in tags):
        raise ValueError("Only Python 3.11 pure Python wheels are supported")
    content = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if len(archive.infolist()) > 256:
            raise ValueError("Too many files in wheel")
        for entry in archive.infolist():
            file = entry.filename
            if (entry.flag_bits & 1 or entry.compress_type not in (0,8)
                    or file != entry.orig_filename or file.startswith("/")
                    or "\\" in file or ":" in file or ".." in file.split("/")
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000
                    or file in content):
                raise ValueError("Invalid wheel entry")
            if entry.is_dir():
                continue
            remaining -= entry.file_size
            if remaining < 0:
                raise ValueError("Wheel too large")
            content[file] = archive.read(entry)
    roots = {f.split("/")[0] for f in content if f.split("/")[0].endswith(".dist-info")}
    if len(roots) != 1:
        raise ValueError("Expected one wheel distribution")
    prefix = roots.pop() + "/"
    metadata = BytesParser().parsebytes(content[prefix+"METADATA"])
    wheel = BytesParser().parsebytes(content[prefix+"WHEEL"])
    if (canonicalize_name(metadata["Name"]) != name or Version(metadata["Version"]) != version
            or wheel.get("Root-Is-Purelib","").lower() != "true"):
        raise ValueError("Wheel identity or platform mismatch")
    if "3.11" not in SpecifierSet(metadata.get("Requires-Python","")):
        raise ValueError("Wheel requires a different Python version")
    record = prefix+"RECORD"
    seen = set()
    for file, digest, size in csv.reader(io.StringIO(content[record].decode())):
        if file in seen or file not in content:
            raise ValueError("Unexpected RECORD entry")
        seen.add(file)
        if file == record:
            continue
        actual = base64.urlsafe_b64encode(hashlib.sha256(content[file]).digest()).decode().rstrip("=")
        if digest != "sha256="+actual or int(size) != len(content[file]):
            raise ValueError("Wheel RECORD mismatch")
    if seen != set(content):
        raise ValueError("Incomplete wheel RECORD")
    modules = {}
    for file, raw in content.items():
        if file.startswith(prefix) or file.endswith(("/py.typed", ".pyi")):
            continue
        top = file.split("/")[0].removesuffix(".py")
        # Data stays in memory. Never load scripts, native code, or bytecode as assets.
        if (resources is not None and "/" in file and top.isidentifier()
                and top + "/__init__.py" in content
                and file.endswith((".txt",".json",".yaml",".yml",".toml",".mo",".bin",".rst",".csv",".xml",".css",".html",".png",".jpg",".svg",".tar.gz"))
                and not any(part in ("", ".", "..") for part in file.split("/"))):
            if file in resources:
                raise ValueError("Duplicate package resource: "+file)
            resources[file] = base64.b64encode(raw).decode("ascii")
            continue
        if (not file.endswith(".py") or top in sys.stdlib_module_names or
                top in {"android","androidx","java","com","org","elyx","elyxcore","ui","extera_utils",
                        "base_plugin","client_utils","plugin_manager","plugin_settings","hook_utils"}):
            raise ValueError("Unsupported wheel file: "+file)
        modules[file] = raw.decode("utf-8-sig")
        compile(modules[file],file,"exec")
    if not modules:
        raise ValueError("Wheel contains no modules")
    requires = []
    for value in metadata.get_all("Requires-Dist", []):
        req = Requirement(value)
        if req.url:
            raise ValueError("External wheel URL unsupported")
        requires.append(str(req))
    return str(name),str(version),modules,requires,remaining

