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

# AxGram adaptation. No global import hooks or changes to sys.path.
import base64, builtins, importlib, importlib.util, importlib.machinery, sys
from types import ModuleType
from pathlib import Path
from ._plugin import ElyxPlugin, _read_wheel_roots
from plugin_bundle import (Asset, Assets, Strings, Values, ResourceNode, ResourceLoader,
                           AssetNotFoundException, AssetsDirNotFoundException, _module_paths, _document)
PLUGIN_NAMESPACE = "ElyxPlugins"
PUBLIC_MODULE = "elyx"
_DATA_SUFFIXES = frozenset((".json", ".yaml", ".yml", ".txt"))
_EXTERNAL_ROOTS = frozenset((
    "android", "androidx", "base_plugin", "client_utils", "com", "de",
    "elyx", "hook_utils", "importlib", "java", "org", "ui",
))
class _DataModule(ModuleType):
    def __getitem__(self, key):
        return self._data[key]

    def get(self, key, default=None):
        return self._data.get(key, default)

    def __contains__(self, key):
        return key in self._data

    def __str__(self):
        return str(self._data)


class ElyxImporter:
    def __init__(self):
        self._wheel_roots = {}

    def invalidate_caches(self):
        self._wheel_roots.clear()

    def _get_wheel_roots(self, plugin_id):
        # Re-read manifests after updates, including same-name replacements.
        return _read_wheel_roots(plugin_id)

    def get_caller_plugin(self):
        from . import _current
        try:
            return _current().plugin
        except RuntimeError:
            return None

    def import_module(self, name, package=None):
        from . import _current
        return _current().dynamic_import(name, package)

    def data_paths(self, data, paths):
        import sys
        result = {}
        packages = {key for key,path in paths.items() if path.endswith("/__init__.py")}
        for source in ("assets","resources"):
            for path in sorted(data.get(source, {})):
                stem, _, ext = path.rpartition(".")
                if "."+ext not in _DATA_SUFFIXES:
                    continue
                parts=stem.split("/")
                if not all(p.isidentifier() for p in parts):
                    continue
                if parts[0] in _EXTERNAL_ROOTS or parts[0] in sys.stdlib_module_names or parts[0] in ("elyxcore","plugin_manager","plugin_settings","extera_utils"):
                    continue
                key=".".join(parts)
                if key in paths or any(k.startswith(key+".") for k in paths):
                    continue
                if any(".".join(parts[:i]) in paths and ".".join(parts[:i]) not in packages for i in range(1,len(parts))):
                    continue
                if key in result:
                    # Prefer JSON, then YAML, then plain text for equal stems.
                    order = (".json",".yaml",".yml",".txt")
                    if order.index("."+ext) >= order.index(Path(result[key][1]).suffix):
                        continue
                result[key] = (source,path)
        for name in tuple(result):
            if any(other.startswith(name+".") for other in result):
                del result[name]
        return result

    def exec_data(self, module, path, encoded):
        from . import LazyDict
        raw = base64.b64decode(encoded, validate=True)
        if path.endswith(".txt"):
            module.content = raw.decode("utf-8-sig")
            return
        data = _document(path,raw)
        module.__class__ = _DataModule
        module._data = data
        for key, value in data.items():
            if isinstance(key,str) and not key.startswith("_") and not hasattr(module,key):
                setattr(module,key, LazyDict(value) if isinstance(value,dict) else value)


importer = ElyxImporter()


class Environment:
    def __init__(self, data, namespace, fallback):
        from elyxcore.settings import SettingsController
        self.data, self.namespace, self.fallback = data, namespace, fallback
        self.modules = {}
        self.paths = _module_paths(data["sources"])
        self.data_paths = importer.data_paths(data,self.paths)
        self.paths.update({k:v[1] for k,v in self.data_paths.items()})
        self.roots = {name.partition(".")[0] for name in self.paths}
        self._imports = None
        self.closed = False
        api = ModuleType("elyx")
        self.plugin = ElyxPlugin(namespace["__id__"],data)
        api.__dict__.update(self.plugin.get_environment_vars())
        api.SettingsController = SettingsController
        api.Asset, api.Assets, api.Strings = Asset, Assets, Strings
        self.modules["elyx"] = api
        self.prefix = "ElyxPlugins." + namespace["__id__"] + "."
        self.scope = namespace["__extera_plugin_scope__"]
        self.scope.ax_environment = self
        import elyxcore
        api.get_environment = elyxcore.get_environment
        api.import_module = elyxcore.import_module
        api.LazyDict = elyxcore.LazyDict
        api.gen, api.gen2 = elyxcore.gen, elyxcore.gen2
        api.__getattr__ = elyxcore.__getattr__
        api.AssetNotFoundException = AssetNotFoundException
        api.AssetsDirNotFoundException = AssetsDirNotFoundException

    def dynamic_import(self,name,package=None):
        if self.closed:
            raise ImportError("Plugin environment closed")
        if package and package.startswith(self.prefix):
            package = package[len(self.prefix):]
        resolved = importlib.util.resolve_name(name,package)
        local = resolved.removeprefix(self.prefix)
        if local == "elyx" or local.partition(".")[0] in self.roots:
            return self.load(local)
        if resolved in ("importlib", "importlib.util", "importlib.metadata", "importlib.resources","pkgutil"):
            return self.import_module(resolved, fromlist=("*",))
        return importlib.import_module(resolved)

    def find_spec(self, name, package=None):
        if self.closed:
            raise ImportError("Plugin environment closed")
        if package:
            package = package.removeprefix(self.prefix)
        key = importlib.util.resolve_name(name,package).removeprefix(self.prefix)
        if key.partition(".")[0] not in self.roots and key != "elyx":
            return importlib.util.find_spec(name,package)
        path = self.paths.get(key)
        if not path and key != "elyx" and not any(k.startswith(key+".") for k in self.paths):
            return None
        return importlib.machinery.ModuleSpec(self.prefix+key,ResourceLoader(self),origin=path,
                is_package=key != "elyx" and (not path or path.endswith("/__init__.py")))

    def importlib_view(self):
        # Keep importlib and sys.modules unchanged outside this plugin.
        if self._imports is None:
            from importlib import metadata
            from packaging.utils import canonicalize_name
            view = ModuleType("importlib")
            view.__dict__.update(vars(importlib))
            view.import_module = self.dynamic_import
            view.util = ModuleType("importlib.util")
            view.util.__dict__.update(vars(importlib.util))
            view.util.find_spec = self.find_spec
            meta = ModuleType("importlib.metadata")
            meta.__dict__.update(vars(metadata))
            def version(distribution_name):
                included = self.data.get("included", {})
                key = canonicalize_name(distribution_name)
                if key in included:
                    return included[key]
                return metadata.version(distribution_name)
            class LocalDistribution(metadata.Distribution):
                def __init__(dist, key):
                    dist.key = key

                def read_text(dist, filename):
                    if filename != "METADATA":
                        return None
                    key = dist.key
                    deps = self.data.get("children",{}).get(key,())
                    return ("Name: " + key + "\nVersion: "+version(key)+"\n"
                            + "".join("Requires-Dist: "+dep+"\n" for dep in deps))

                def locate_file(dist, path):
                    raise FileNotFoundError("In-memory plugin distribution")

            def distribution(distribution_name):
                key = canonicalize_name(distribution_name)
                if key in self.data.get("included",{}):
                    return LocalDistribution(key)
                return metadata.distribution(distribution_name)
            meta.distribution = distribution
            meta.metadata = lambda distribution_name: distribution(distribution_name).metadata
            meta.requires = lambda distribution_name: distribution(distribution_name).requires
            meta.version = version
            view.metadata = meta
            from importlib import resources
            import pkgutil
            def local_package(package):
                if isinstance(package,str) and package.removeprefix(self.prefix).partition(".")[0] in self.roots:
                    return self.load(package.removeprefix(self.prefix))
                return package
            view.resources = ModuleType("importlib.resources")
            view.resources.__dict__.update(vars(resources))
            def adapt(fn):
                def resolved(package,*args,**kwargs):
                    return fn(local_package(package),*args,**kwargs)
                return resolved
            for key in ("files","read_text","read_binary","open_text","open_binary","is_resource","contents","path"):
                if hasattr(resources,key):
                    setattr(view.resources,key,adapt(getattr(resources,key)))
            self._pkgutil = ModuleType("pkgutil")
            self._pkgutil.__dict__.update(vars(pkgutil))
            def get_data(package,resource):
                key=package.removeprefix(self.prefix)
                if key.partition(".")[0] in self.roots:
                    return ResourceNode(self,key.replace(".","/")).joinpath(resource).read_bytes()
                return pkgutil.get_data(package,resource)
            self._pkgutil.get_data=get_data
            self._imports = view
        return self._imports

    def load(self,name):
        if self.closed:
            raise ImportError("Plugin environment closed")
        if name in self.modules:
            return self.modules[name]
        path = self.paths.get(name)
        if path is None and not any(k.startswith(name+".") for k in self.paths):
            # Some libraries expose virtual submodules via a namespaced finder.
            if "." in name and name.partition(".")[0] in self.roots:
                self.load(name.partition(".")[0])
                qualified = self.prefix + name
                if qualified in sys.modules:
                    return sys.modules[qualified]
                for finder in tuple(sys.meta_path):
                    if getattr(type(finder), "__module__", "").startswith(self.prefix):
                        lookup = getattr(finder, "find_spec", None)
                        spec = lookup(qualified, None) if lookup else None
                        if spec is not None and spec.loader is not None:
                            mod = importlib.util.module_from_spec(spec)
                            sys.modules[qualified] = mod
                            try:
                                spec.loader.exec_module(mod)
                            except BaseException:
                                sys.modules.pop(qualified, None)
                                raise
                            self.modules[name] = mod
                            return mod
            raise ModuleNotFoundError(name)
        parent,_,leaf = name.rpartition(".")
        owner = self.load(parent) if parent else None
        if name in self.modules:
            return self.modules[name]
        mod = ModuleType(self.prefix+name)
        pkg = not path or path.endswith("/__init__.py")
        mod.__dict__.update(__spec__=self.find_spec(name),__file__=path or name,__package__=name if pkg else parent,
                            __extera_plugin_scope__=self.scope,
                            __builtins__=dict(vars(builtins),__import__=self.import_module))
        mod.__loader__ = mod.__spec__.loader
        if pkg:
            mod.__path__ = []
        self.modules[name] = mod
        sys.modules[mod.__name__] = mod
        try:
            if name in self.data_paths:
                source, location = self.data_paths[name]
                importer.exec_data(mod,location,self.data[source][location])
            elif path:
                exec(compile(self.data["sources"][path],path,"exec"),vars(mod))
        except BaseException:
            self.modules.pop(name,None)
            sys.modules.pop(self.prefix+name,None)
            raise
        if owner:
            setattr(owner,leaf,mod)
        return mod

    def import_module(self,name,globals=None,locals=None,fromlist=(),level=0):
        if level and not globals["__package__"] and level == 1:
            if not name:
                for part in fromlist:
                    self.load(part)
                return Values(self.modules)
        elif level:
            name = importlib.util.resolve_name("."*level+name,globals["__package__"])
        name = name.removeprefix(self.prefix)
        first = name.split(".")[0]
        if not level and name == "pkgutil":
            self.importlib_view()
            return self._pkgutil
        if not level and name in ("importlib","importlib.metadata","importlib.util","importlib.resources"):
            view = self.importlib_view()
            if name == "importlib":
                for part in fromlist or ():
                    if part != "*" and not hasattr(view,part):
                        lib = self.fallback(name,globals,locals,(part,),0)
                        if hasattr(lib,part):
                            setattr(view,part,getattr(lib,part))
            return getattr(view,name.split(".")[1]) if "." in name and fromlist else view
        if first != "elyx" and first not in self.roots:
            if level:
                raise ImportError(name)
            return self.fallback(name,globals,locals,fromlist,level)
        mod = self.load(name)
        for part in fromlist or ():
            if not hasattr(mod,part) and (name+"."+part in self.paths or any(k.startswith(name+"."+part+".") for k in self.paths)):
                self.load(name+"."+part)
        return mod if fromlist else self.load(first)

    def start(self):
        for name,path in self.paths.items():
            if path == self.data["main"]:
                return self.load(name)
        raise ImportError("No entry point")

    def close(self):
        self.closed = True
        self._imports = None
        for name,module in self.modules.items():
            key = self.prefix+name
            if sys.modules.get(key) is module:
                del sys.modules[key]
        for finder in tuple(sys.meta_path):
            if getattr(type(finder), "__module__", "").startswith(self.prefix):
                if finder in sys.meta_path:
                    sys.meta_path.remove(finder)
        for key in tuple(sys.modules):
            if key.startswith(self.prefix):
                sys.modules.pop(key, None)
        self.modules.clear()
        self.scope.ax_environment = None

