"""Elyx archives. Android preview accepts a declared DEX asset, never executable dependencies."""
import ast
import base64
import builtins
import importlib.machinery
import importlib.util
import io
import json
from pathlib import PurePosixPath
import re
import sys
from types import ModuleType
from zipfile import ZipFile, is_zipfile
from packaging.specifiers import SpecifierSet

MARK = "__ax_bundle__ = "
LIMIT = 2_000_000


def _document(name, data):
    if len(data) > 65536:
        raise ValueError("Manifest too large")
    if name.endswith(".json"):
        obj = json.loads(data)
    elif name.endswith((".yaml", ".yml")):
        import yaml
        if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(data)):
            raise ValueError("YAML aliases unsupported")
        obj = yaml.safe_load(data)
    else:
        raise ValueError("Expected JSON or YAML")
    if not isinstance(obj, dict):
        raise ValueError("Expected a mapping in " + name)
    return obj


def _name(files, stem):
    matches = [stem + ext for ext in (".json", ".yaml", ".yml") if stem + ext in files]
    if len(matches) > 1:
        raise ValueError("Ambiguous " + stem)
    return next(iter(matches), None)


def prepare(encoded):
    return prepare_bytes(base64.b64decode(encoded, validate=True))


def prepare_bytes(raw, *, installed=False, password=None):
    from elyxcore._install import ArchiveEncryptionError
    try:
        return _prepare_bytes(raw, installed, password)
    except ArchiveEncryptionError:
        raise
    except Exception as error:
        raise ValueError(f"Invalid plugin: {error}") from error


def _prepare_bytes(raw, installed, password=None):
    if len(raw) > LIMIT:
        raise ValueError("File exceeds 2 MB")
    if not raw.startswith(b"PK") or not is_zipfile(io.BytesIO(raw)):
        text = raw.decode("utf-8-sig")
        if not installed and text.startswith(MARK):
            raise ValueError("Reserved internal plugin format")
        return text
    from elyxcore._install import read_entries
    with ZipFile(io.BytesIO(raw)) as z:
        files = read_entries(z, password.encode("utf8") if password else None)
    return _prepare_entries(files)


def _prepare_entries(files):
    total = sum(map(len, files.values()))
    ref = _name(files, "refmap")
    ref = _document(ref, files[ref]) if ref else {}
    dex_files = [name for name in files if name.lower().endswith(".dex")]
    if dex_files:
        import ax_native_ui
        root = ref.get("assets")
        if (not ax_native_ui.available() or not isinstance(root, str) or not root.rstrip("/")
                or len(dex_files) != 1
                or not dex_files[0].startswith(root.rstrip("/") + "/")
                or not re.fullmatch(r"(?:dex/)?[A-Za-z0-9_-]+[.]dex", dex_files[0][len(root.rstrip("/"))+1:])):
            raise ValueError("Unsupported executable dependency: " + dex_files[0])
        data = files[dex_files[0]]
        if (len(data) < 112 or not re.fullmatch(rb"dex\n0(35|37|38|39|40)\x00", data[:8])
                or int.from_bytes(data[32:36], "little") != len(data)
                or data[36:44] != bytes.fromhex("7000000078563412")):
            raise ValueError("Invalid Android DEX asset")
    main = ref.get("main", "main.py")
    path = ref.get("metainfo") or _name(files, "metainfo")
    if path not in files or main not in files or not main.endswith(".py"):
        raise ValueError("Missing Elyx manifest or Python entry point")
    meta = {k.strip("_"): v for k,v in _document(path,files[path]).items()}
    if not all(isinstance(meta.get(k),str) and meta[k].strip() for k in ("id","name")):
        raise ValueError("Missing plugin id or name")
    from _sdk_version import version_str
    for key, current in (("app_version","13.4.6"),("min_version","13.4.6"),("sdk_version",version_str)):
        spec = str(meta.get(key) or "")
        if spec and current not in SpecifierSet((">=" if spec[0].isdigit() else "") + spec):
            raise ValueError("Unsupported " + key + ": " + spec)
    from plugin_requirements import split_requirements, external_requirements, plugin_constraints
    from plugin_wheels import read_wheel
    req = meta.get("requirements") or []
    if isinstance(req,str):
        req = split_requirements(req)
    from elyxcore._install import requirements
    versions, links = requirements(meta)
    if not isinstance(req,list) or not all(isinstance(s,str) for s in req):
        raise ValueError("Invalid requirements")
    from elyxcore._plugin import ElyxPlugin
    included, modules, resources, children = ElyxPlugin.bundled_wheels(files,ref,LIMIT-total)
    external = external_requirements(req, included, children)
    meta.update(requirements=external,dependencies=list(versions),version=str(meta.get("version","1.0.0")))
    sources = modules
    assets = {}
    for name,data in files.items():
        if name.endswith(".py"):
            text = data.decode("utf-8-sig")
            compile(text,name,"exec")
            sources[name] = text
        elif not name.endswith(".whl") and name not in (path, _name(files,"refmap")):
            assets[name] = base64.b64encode(data).decode("ascii")
    if len(sources) > 256:
        raise ValueError("Too many Python modules")
    _module_paths(sources)
    bundle = dict(resources=resources,included=included,children=children,versions=versions,main=main,refmap=ref,meta=meta,sources=sources,assets=assets)
    if links:
        bundle["dependency_links"] = links
    if dex_files:
        bundle["android_asset"] = dex_files[0]
    header = "".join("__"+k+"__ = "+repr(meta[k])+"\n" for k in
                     ("id","name","version","author","description","icon","requirements","dependencies","app_version","min_version","sdk_version","category")
                     if k in meta and meta[k] and isinstance(meta[k],(str,list)))
    result = MARK + repr(json.dumps(bundle,ensure_ascii=False,allow_nan=False)) + "\n" + header
    if len(result.encode()) > LIMIT:
        raise ValueError("Plugin too large for local storage")
    return result


def decode(source):
    if source.startswith(MARK):
        first,_,header = source.partition("\n")
        data = json.loads(ast.literal_eval(first[len(MARK):]))
        if (not isinstance(data,dict) or not isinstance(data.get("sources"),dict)
                or data.get("main") not in data["sources"] or len(data["sources"]) > 256
                or not all(isinstance(v,str) for v in data["sources"].values())):
            raise ValueError("Invalid bundle")
        return data


def display(source):
    data = decode(source)
    if not data:
        return source
    return "\n\n".join("# "+k+"\n"+v for k,v in data["sources"].items())


class Values(dict):
    def __getattr__(self,key):
        if key not in self:
            raise AttributeError(key)
        return self[key]


class AssetNotFoundException(AttributeError):
    pass


class AssetsDirNotFoundException(FileNotFoundError):
    pass


def normalize_name(name):
    return re.sub("[^A-Za-z0-9]", "_", name)


class Asset:
    @classmethod
    def from_path(cls, path):
        from pathlib import Path
        if hasattr(path, "getAbsolutePath"):
            path = str(path.getAbsolutePath())
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(str(path))
        asset = cls(path.name, None)
        asset._local_path = path.resolve()
        return asset

    @property
    def dir_path(self):
        return self.path.parent

    def __init__(self, path, value):
        self.filename = path.split("/")[-1]
        self.name = normalize_name(self.filename.rsplit(".",1)[0])
        self.ext = self.filename.split(".")[-1]
        self.archive_path = path
        self._data = value

    @property
    def path(self):
        if self._data is None:
            return self._local_path
        import hashlib
        import os
        import tempfile
        from pathlib import Path
        from file_utils import get_cache_dir
        data = self.content_bytes()
        suffix = self.ext.lower()
        if not re.fullmatch("[a-z0-9]{1,12}", suffix):
            suffix = "bin"
        cache = Path(get_cache_dir()) / "ax-elyx-resources"
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = cache / (hashlib.sha256(data).hexdigest() + "." + suffix)
        if target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data:
            return target
        with tempfile.NamedTemporaryFile(dir=cache,delete=False) as tmp:
            tmp.write(data)
        try:
            os.replace(tmp.name,target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return target

    @property
    def path_str(self):
        return str(self.path)

    @property
    def java_file(self):
        from java.io import File
        return File(self.path_str)

    def to_image_location(self):
        from org.telegram.messenger import ImageLocation
        return ImageLocation.getForPath(self.path_str)

    def to_drawable(self):
        from android.graphics.drawable import Drawable
        return Drawable.createFromPath(self.path_str)

    @staticmethod
    def _size(width,height):
        if not (0 < width <= 4096 and 0 < height <= 4096):
            raise ValueError("Invalid asset dimensions")
        return int(width),int(height)

    @staticmethod
    def _drawable(bitmap):
        from android.graphics.drawable import BitmapDrawable
        from org.telegram.messenger import ApplicationLoader
        return BitmapDrawable(ApplicationLoader.applicationContext.getResources(), bitmap)

    def to_bitmap_drawable(self,width=32,height=32):
        from android.graphics import Bitmap, BitmapFactory
        width,height = self._size(width,height)
        options = BitmapFactory.Options()
        options.inJustDecodeBounds = True
        path = self.path_str
        BitmapFactory.decodeFile(path,options)
        if min(options.outWidth,options.outHeight) <= 0:
            raise ValueError("Invalid bitmap")
        sample = 1
        while options.outWidth * options.outHeight > 4194304 * sample * sample:
            sample *= 2
        options.inJustDecodeBounds = False
        options.inSampleSize = sample
        bitmap = BitmapFactory.decodeFile(path,options)
        if bitmap is None:
            raise ValueError("Invalid bitmap")
        return self._drawable(Bitmap.createScaledBitmap(bitmap,width,height,True))

    def to_lottie_drawable(self,width=32,height=32):
        from org.telegram.messenger import AndroidUtilities
        from org.telegram.ui.Components import RLottieDrawable
        width,height = self._size(width,height)
        return RLottieDrawable(self.java_file,None,AndroidUtilities.dp(width),
                               AndroidUtilities.dp(height),None,False,None,0,False)

    def to_svg_bitmap(self,width=32,height=32,white=False):
        from org.telegram.messenger import SvgHelper
        width,height = self._size(width,height)
        return SvgHelper.getBitmap(self.content_string(),width,height,white)

    def to_svg_drawable(self,width=None,height=None,*args):
        if width is None and height is None:
            from org.telegram.messenger import SvgHelper
            return SvgHelper.getDrawable(self.content_string())
        return self._drawable(self.to_svg_bitmap(width,height,*args))

    def to_svg_thumb(self,color_key,alpha):
        drawable = self.to_svg_drawable()
        if drawable is not None:
            drawable.setupGradient(color_key,alpha,False)
        return drawable

    def content_bytes(self):
        if self._data is None:
            with self.path.open("rb") as stream:
                data = stream.read(LIMIT+1)
            if len(data) > LIMIT:
                raise ValueError("Asset too large")
            return data
        return base64.b64decode(self._data,validate=True)

    def content_string(self):
        return self.content_bytes().decode("utf-8-sig")

    def content_json(self):
        return json.loads(self.content_string())

    def content_yaml(self):
        return _document(self.filename,self.content_bytes())

    def content(self):
        if self.ext in ("yaml","yml"):
            return self.content_yaml()
        if self.ext == "json":
            return self.content_json()
        try:
            return self.content_string()
        except UnicodeDecodeError:
            return self.content_bytes()


class Strings(Values):
    def __init__(self,all_strings=None):
        super().__init__(all_strings or {})

    @property
    def all_strings(self):
        return dict(self)

    @staticmethod
    def get_current_language():
        try:
            from java.util import Locale
            return str(Locale.getDefault().getLanguage())
        except ImportError:
            return "en"

    @staticmethod
    def pluralization_string(number,words):
        n = abs(number)
        index = 2
        if not 11 <= n % 100 <= 14:
            if n % 10 == 1:
                index = 0
            elif 2 <= n % 10 <= 4:
                index = 1
        return f"{number} {words[index]}"

    def pluralize(self,number,key):
        return self.pluralization_string(number,self(key))

    def __getattr__(self,key):
        if not key.startswith("_"):
            missing = object()
            value = self.get_with_locale(key,missing)
            if value is not missing:
                return value
        raise AttributeError(key)

    def get_with_locale(self,key,default=None,locale=None):
        locale = locale or self.get_current_language()
        for code in (locale,locale.replace("-", "_"),locale.replace("_","-"),locale.replace("-", "_").split("_")[0],"en"):
            table = dict.get(self,code)
            if isinstance(table,dict) and key in table:
                return table[key]
        return dict.get(self,key,default)

    def __getitem__(self,key):
        return self.get_with_locale(key,key)

    def get(self,key,default=None):
        return self.get_with_locale(key,default)

    def __call__(self,key,*args,default=None,locale=None,**kwargs):
        value = self.get_with_locale(key,key if default is None else default,locale)
        return value.format(*args,**kwargs) if isinstance(value,str) and (args or kwargs) else value


class Assets:
    def __init__(self,data,parent=None):
        self._parent = parent
        self.items = data["assets"]
        self.language_path = data["refmap"].get("strings")
        self.root = data["refmap"].get("assets","assets").rstrip("/")+"/"

    @property
    def parent(self):
        if self._parent is None:
            raise AssetsDirNotFoundException("Already at asset root")
        return self._parent

    def read_bytes(self,name):
        asset = self.get(name)
        if not isinstance(asset, Asset):
            raise IsADirectoryError(name)
        return asset.content_bytes()

    def read_text(self,name):
        return self.read_bytes(name).decode("utf-8-sig")

    def __iter__(self):
        return iter(sorted({k[len(self.root):].split("/")[0] for k in self.items if k.startswith(self.root)}))

    def __len__(self):
        return sum(1 for _ in self)

    def get(self,name):
        if not isinstance(name,str) or any(part in ("",".","..") for part in name.split("/")):
            raise AssetNotFoundException(name)
        first,_,tail = name.partition("/")
        keys = list(iter(self))
        if first not in keys:
            first = next((k for k in keys if first in (normalize_name(k.split(".")[0]), normalize_name(k.rsplit(".",1)[0]))),first)
        path = self.root+first
        if path in self.items:
            if tail:
                raise AssetNotFoundException(name)
            return Asset(path,self.items[path])
        if first not in keys:
            raise AssetNotFoundException(name)
        child = Assets({"assets":self.items, "refmap":{"assets":path}},parent=self)
        return child.get(tail) if tail else child

    __getitem__ = __getattr__ = get

    def __contains__(self,name):
        try:
            self.get(name)
            return True
        except AttributeError:
            return False

    def strings(self):
        path = self.language_path or _name(self.items,"strings")
        if path and path not in self.items:
            result = Strings()
            prefix = path.rstrip("/")+"/"
            for name in sorted(self.items):
                if not name.startswith(prefix) or not name.endswith((".json",".yaml",".yml")):
                    continue
                base = name[len(prefix):]
                if "/" in base:
                    continue
                stem = base.rsplit(".",1)[0]
                locale = stem.removeprefix("strings_") if stem.startswith("strings_") else (
                    stem if re.fullmatch("[a-z]{2,3}([_-][A-Za-z]{2,4})?",stem) else
                    stem.rsplit("_",1)[1] if "_" in stem else "en")
                result.setdefault(locale,{}).update(_document(name,base64.b64decode(self.items[name])))
            return result
        if not path:
            return Strings()
        return Strings(_document(path, base64.b64decode(self.items[path])))


def _module_paths(sources):
    paths = {}
    packages = set()
    for path in sources:
        parts = path[:-3].split("/")
        if parts[-1] == "__init__":
            parts.pop()
        name = ".".join(parts)
        if (not path.endswith(".py") or name in paths or not parts or parts[0] == "elyx"
                or not all(p.isidentifier() for p in parts)):
            raise ValueError("Ambiguous Python module: "+path)
        paths[name] = path
        packages.update(".".join(parts[:i]) for i in range(1,len(parts)))
    for parent in packages.intersection(paths):
        if not paths[parent].endswith("/__init__.py"):
            raise ValueError("Conflicting module and package: "+parent)
    return paths


class ResourceNode:
    def __init__(self, env, key):
        self.env, self.key = env, key

    @property
    def name(self):
        return self.key.rsplit("/", 1)[-1]

    def _entries(self):
        if self.env.closed:
            raise ImportError("Plugin environment closed")
        return self.env.data.get("resources", {})

    def is_file(self):
        return self.key in self._entries()

    def is_dir(self):
        return any(k.startswith(self.key+"/") for k in self._entries())

    def iterdir(self):
        prefix = self.key+"/"
        for leaf in sorted({k[len(prefix):].split("/")[0] for k in self._entries() if k.startswith(prefix)}):
            yield self.joinpath(leaf)

    def joinpath(self, *parts):
        key = self.key
        for part in parts:
            for leaf in str(part).split("/"):
                if not leaf or leaf in (".","..") or chr(92) in leaf or ":" in leaf:
                    raise ValueError("Invalid resource path")
                key += "/"+leaf
        return type(self)(self.env,key)

    __truediv__ = joinpath

    def read_bytes(self):
        data = self._entries().get(self.key)
        if data is None:
            raise FileNotFoundError(self.key)
        return base64.b64decode(data,validate=True)

    def open(self, mode="r", *args, **kwargs):
        if mode not in ("r","rt","rb"):
            raise ValueError("Read-only resource")
        stream = io.BytesIO(self.read_bytes())
        return stream if mode == "rb" else io.TextIOWrapper(stream,*args,**kwargs)

    def read_text(self,encoding="utf-8",errors="strict"):
        return self.read_bytes().decode(encoding or "utf-8",errors or "strict")


class ResourceLoader:
    def __init__(self,env):
        self.env=env

    def get_data(self,path):
        return ResourceNode(self.env,path.replace(chr(92),"/")).read_bytes()

    def get_resource_reader(self,fullname):
        from importlib.resources.abc import TraversableResources
        node=ResourceNode(self.env,fullname.removeprefix(self.env.prefix).replace(".","/"))
        class Reader(TraversableResources):
            def files(self):
                return node
        return Reader()


def __getattr__(name):
    if name == "Environment":
        from elyxcore._importer import Environment
        return Environment
    raise AttributeError(name)
