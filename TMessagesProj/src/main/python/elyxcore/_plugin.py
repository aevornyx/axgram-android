# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.

from __future__ import annotations

# AxGram adaptation. Archives run from validated in-memory sources.
# The unpacked SDK interface commits isolated roots only after all wheels validate.
from dataclasses import dataclass, field
from typing import Dict, Any
import hashlib, json, os, re, shutil, tempfile, threading, io
from pathlib import Path
from zipfile import ZipFile
from plugin_wheels import read_wheel

PluginsController = None
_lock = threading.RLock()


from ._install import ArchiveEncryptionError


class SecurityError(ValueError):
    pass


class ElyxPlugin:
    @dataclass
    class Structure:
        refmap: Dict[str, Dict[str, str]] = field(default_factory=dict)
        metainfo: Dict[str, Any] = field(default_factory=dict)
        assets: str = ""
        strings: Dict[str, Dict[str, Any]] = field(default_factory=dict)
        main_file_path: str = ""
        wheels_path: str = ""
        validation_result: Any = None

    def __init__(self, plugin_id, data):
        from plugin_bundle import Assets, Values
        from .settings import SettingsController
        self.id = plugin_id
        self._data = data
        self.assets = Assets(data)
        self.structure = self.Structure(refmap=Values(data["refmap"]), metainfo=Values(data["meta"]),
            assets=self.assets.root, strings=self.assets.strings(), main_file_path=data.get("main",""),
            wheels_path=data["refmap"].get("wheels","wheels"))
        self.settings = SettingsController(plugin_id)

    @classmethod
    def from_archive(cls, plzip: ZipFile):
        from plugin_bundle import _prepare_entries, decode
        from ._install import read_entries
        data = decode(_prepare_entries(read_entries(plzip, plzip.pwd)))
        return cls(data["meta"]["id"], data)

    @classmethod
    def read_metainfo(cls, plzip: ZipFile):
        from plugin_bundle import _name, _document, Assets
        from ._install import read_entries
        import base64
        files = read_entries(plzip, plzip.pwd)
        name = _name(files, "refmap")
        ref = _document(name, files[name]) if name else {}
        path = ref.get("metainfo") or _name(files, "metainfo")
        if path not in files:
            raise ValueError("Missing Elyx manifest")
        meta = {k.strip("_"):v for k,v in _document(path,files[path]).items()}
        assets = Assets({"refmap":ref,"assets":{k:base64.b64encode(v).decode("ascii")
                        for k,v in files.items() if k != path and k != name}})
        return meta, assets.strings()

    @staticmethod
    def is_plugin_dir(dir_path):
        root = Path(dir_path)
        return any((root / (stem + ext)).is_file() for stem in ("refmap","metainfo")
                   for ext in (".json",".yml",".yaml"))

    def get_file_content(self, f=None, path=None):
        import base64
        key = path if path is not None else getattr(f, "filename", f)
        key = str(key)
        if key in self._data["sources"]:
            return self._data["sources"][key]
        if key in self._data["assets"]:
            return base64.b64decode(self._data["assets"][key]).decode("utf-8-sig")
        raise FileNotFoundError(key)

    def get_strings(self, files=None):
        return self.structure.strings

    def get_refmap(self, files=None):
        return self.structure.refmap

    def get_metainfo(self, files=None, with_defaults=True):
        return self.structure.metainfo

    def get_environment_vars(self):
        return dict(settings=self.settings, strings=self.structure.strings, assets=self.assets,
                    metainfo=self.structure.metainfo, refmap=self.structure.refmap)

    @staticmethod
    def bundled_wheels(files, ref, remaining):
        included, modules, resources, children = {}, {}, {}, {}
        for name, data in files.items():
            if not name.lower().endswith(".whl"):
                continue
            if not ref.get("wheels") or not name.startswith(ref["wheels"].rstrip("/")+"/"):
                raise ValueError("Undeclared wheel directory")
            key,version,entries,extra,remaining = read_wheel(name,data,remaining,resources)
            if key in included or set(entries).intersection(files) or set(entries).intersection(modules):
                raise ValueError("Conflicting bundled wheel: "+key)
            included[key] = version
            modules.update(entries)
            children[key] = extra
        return included, modules, resources, children


WHEEL_ROOTS_FILE = "roots.json"


def _wheels_base_dir(pluginId):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,31}",pluginId):
        raise SecurityError("Invalid plugin ID")
    controller = PluginsController
    if controller is None:
        from com.exteragram.messenger.plugins import PluginsController as controller
    obj = controller.getInstance()
    base = Path(str(obj.getPluginsDir() if hasattr(obj,"getPluginsDir") else obj.pluginsDir))
    parent = base / "elyx_local_libs"
    target = parent / pluginId
    if parent.is_symlink() or target.is_symlink() or target.resolve().parent != base.resolve() / "elyx_local_libs":
        raise SecurityError("Invalid library directory")
    return target


def _get_wheels_lib_dir(pluginId: str) -> Path:
    path = _wheels_base_dir(pluginId)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _wheel_dir_name(whl: Path, raw=None) -> str:
    return f"{whl.stem}-{hashlib.sha256(whl.read_bytes() if raw is None else raw).hexdigest()[:16]}"


def _read_wheel_roots(pluginId: str) -> tuple[Path, ...]:
    lib_dir = _wheels_base_dir(pluginId)
    try:
        names = json.loads((lib_dir / WHEEL_ROOTS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    if not isinstance(names, list):
        return ()
    roots = []
    for name in names:
        if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or os.sep in name:
            continue
        root = lib_dir / name
        if root.is_dir() and not root.is_symlink() and root.resolve().parent == lib_dir.resolve() and re.fullmatch(r"[A-Za-z0-9_.+-]+-[0-9a-f]{16}", name):
            roots.append(root)
    return tuple(roots)


def _clear_local_wheels(pluginId):
    with _lock:
        lib = _wheels_base_dir(pluginId)
        if lib.exists():
            shutil.rmtree(lib)


def _install_local_wheels(plugin, pluginId):
    with _lock:
        directory = Path(plugin.dir_path).resolve()
        relative = plugin.structure.wheels_path
        if not relative:
            return _clear_local_wheels(pluginId)
        wheels = (directory / relative).resolve()
        if not wheels.is_relative_to(directory):
            raise SecurityError("Invalid wheel directory")
        files = sorted(wheels.glob("*.whl"))
        if not files:
            return _clear_local_wheels(pluginId)
        if len(files)>64:
            raise SecurityError("Too many wheels")
        lib = _get_wheels_lib_dir(pluginId)
        names, budget, modules = [], 6000000, set()
        with tempfile.TemporaryDirectory(dir=lib) as temp:
            stage = Path(temp)
            for whl in files:
                if (not whl.is_file() or whl.is_symlink() or whl.stat().st_size>6000000
                        or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",whl.name)):
                    raise SecurityError("Invalid wheel")
                raw = whl.read_bytes()
                name = _wheel_dir_name(whl,raw)
                names.append(name)
                target = stage / name
                target.mkdir()
                with ZipFile(io.BytesIO(raw)) as archive:
                    entries = archive.infolist()
                    if len(entries)>256:
                        raise SecurityError("Too many entries")
                    if any(".dist-info/" in e.filename for e in entries):
                        read_wheel(whl.name, raw, budget, {})
                    elif not entries or not all(e.filename.endswith(".py") for e in entries):
                        raise SecurityError("Only plain source modules allowed without metadata")
                    for entry in entries:
                        path = entry.filename
                        budget -= entry.file_size
                        if (budget<0 or path!=entry.orig_filename or ":" in path or chr(92) in path
                                or any(x in ("",".","..") for x in path.rstrip("/").split("/"))
                                or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                            raise SecurityError("Invalid wheel path or size")
                        if entry.is_dir():
                            continue
                        if path in modules:
                            raise SecurityError("Conflicting wheel entries")
                        modules.add(path)
                        out = target / path
                        out.parent.mkdir(parents=True, exist_ok=True)
                        content=archive.read(entry)
                        if path.endswith(".py"):
                            compile(content, path, "exec")
                        with out.open("xb") as stream:
                            stream.write(content)
            for name in names:
                dest=lib/name
                if dest.is_symlink():
                    raise SecurityError("Invalid library root")
                if not dest.is_dir():
                    (stage/name).rename(dest)
            manifest=stage/WHEEL_ROOTS_FILE
            manifest.write_text(json.dumps(names),encoding="utf-8")
            os.replace(manifest,lib/WHEEL_ROOTS_FILE)
        for old in lib.iterdir():
            if old.name not in names and old.is_dir() and not old.is_symlink():
                shutil.rmtree(old,ignore_errors=True)
