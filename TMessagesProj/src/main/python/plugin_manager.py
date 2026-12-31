import ast
import plugin_bundle
import plugin_packages
from plugin_requirements import version_problem
from extera_utils import lifecycle
from functools import wraps
import hashlib
import builtins
import importlib.util
import json
import logging
import os
import platform
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

from base_plugin import AppEvent, BasePlugin, HookResult, HookStrategy, hook_account
from method_hooks import MethodHookParam
from plugin_catalog import fetch_index, fetch_plugin
from plugin_compatibility import compatibility_gaps, embedded_xposed
import ax_native_ui
from plugin_lab import analysis_report, compare_reports, read_metadata
from ui.settings import Custom, Divider, EditText, Header, Input, Selector, SimpleSettingFactory, Switch, Text

logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

_active = {}
_loading_roots = set()
_errors = {}
_hook_state_listener = None

_HOOKS = {
    "pre": ("pre_request_hook", "request"),
    "post": ("post_request_hook", "response"),
    "update": ("on_update_hook", "update"),
    "updates": ("on_updates_hook", "updates"),
    "send": ("on_send_message_hook", "params"),
}


def install_hook_state_listener(listener):
    global _hook_state_listener
    _hook_state_listener = listener
    _publish_hook_state()


def _publish_hook_state():
    if _hook_state_listener is not None:
        _hook_state_listener.setEnabled(any(getattr(plugin, "_ax_request_hooks", None)
                                 or getattr(plugin, "_send_hook_priority", None) is not None
                                 for plugin in list(_active.values())))
        events = {entry[0] for plugin in list(_active.values())
                  for entry in getattr(plugin, "_method_hooks", {}).copy().values()}
        _hook_state_listener.setMethodEvents(",".join(sorted(events)))
        menus = {item.menu_type.value for plugin in list(_active.values())
                 for item in getattr(plugin, "_menu", {}).copy().values()}
        _hook_state_listener.setMenus(",".join(sorted(menus)))


def begin_method_hook(event, target, args):
    handlers = []
    for plugin in list(_active.values()):
        for handle, entry in getattr(plugin, "_method_hooks", {}).copy().items():
            if entry[0] == event:
                handlers.append((plugin, handle, entry))
    if not handlers:
        return None
    if event in ("publicTgIntent", "publicTgUrl"):
        from intents import dispatch_link
        return dispatch_link(event, args[0], handlers, _method_hook_active, _run_method_callback)
    param = MethodHookParam(handlers[0][2][2], target, args)
    reached = []
    for plugin, handle, entry in sorted(handlers, key=lambda row: -row[2][1]):
        if not _method_hook_active(plugin, handle):
            continue
        _, _, method, before, after, before_filters, after_filters = entry
        reached.append((plugin, handle, method, after, after_filters))
        _run_method_callback(plugin, param, method, before, before_filters)
        if param.skip_original:
            break
    return [(param, reached), param.skip_original, param._result, *param.args]


def finish_method_hook(state, args, result):
    param, reached = state
    param.args = list(args)
    param._result = result
    param.skip_original = False
    for plugin, handle, method, after, filters in reversed(reached):
        if _method_hook_active(plugin, handle):
            _run_method_callback(plugin, param, method, after, filters)
    return [param.skip_original, param._result]


def _method_hook_active(plugin, handle):
    return _active.get(plugin._plugin_id) is plugin and handle in plugin._method_hooks


def _run_method_callback(plugin, param, method, callback, filters):
    if callback is None:
        return
    param.method = method
    old_args, old_skip, old_result = list(param.args), param.skip_original, param._result
    try:
        configured = getattr(callback, "__hook_filters__", getattr(callback, "_hook_filters", ()))
        if callable(configured):
            configured = configured(getattr(callback, "__self__", None))
        with lifecycle.plugin_context(getattr(plugin, "_plugin_id", None)):
            if all(check(param) for check in (*(configured or ()), *filters)):
                callback(param)
    except Exception:
        param.args, param.skip_original, param._result = old_args, old_skip, old_result
        plugin.logger.exception("Method hook failed: %s", method)


def dispatch_hook(phase, name, alias, account, value, error):
    callback_name, field = _HOOKS[phase]
    handlers = []
    for plugin in list(_active.values()):
        callback = getattr(plugin, callback_name)
        if getattr(callback, "__func__", None) is getattr(BasePlugin, callback_name):
            continue
        if phase == "send":
            priority = getattr(plugin, "_send_hook_priority", None)
            if priority is not None:
                handlers.append((priority, plugin, callback, ""))
            continue
        matches = [(priority, matched_name)
                   for (pattern, partial), priority in getattr(plugin, "_ax_request_hooks", {}).copy().items()
                   for matched_name in (name, alias)
                   if matched_name and (pattern in matched_name if partial else pattern == matched_name)]
        if matches:
            priority, matched_name = max(matches, key=lambda match: match[0])
            handlers.append((priority, plugin, callback, matched_name))

    changed = False
    error_changed = False
    account_token = hook_account.set(account)
    try:
        for _, plugin, callback, matched_name in sorted(handlers, key=lambda handler: -handler[0]):
            if _active.get(plugin._plugin_id) is not plugin:
                continue
            try:
                with lifecycle.plugin_context(plugin._plugin_id):
                    if phase == "send":
                        result = callback(account, value)
                    elif phase == "post":
                        result = callback(matched_name, account, value, error)
                    else:
                        result = callback(matched_name, account, value)
                if not isinstance(result, HookResult) or result.strategy is HookStrategy.DEFAULT:
                    continue
                if result.strategy is HookStrategy.CANCEL:
                    return [True, None]
                if result.strategy in (HookStrategy.MODIFY, HookStrategy.MODIFY_FINAL):
                    if phase == "post" and value is None and error is not None:
                        # Keep a failed response a failure. Never fabricate a success.
                        if type(result.error) is not type(error):
                            continue
                        error = result.error
                        error_changed = True
                        if result.strategy is HookStrategy.MODIFY_FINAL:
                            break
                        continue
                    replacement = getattr(result, field)
                    if phase == "send" and replacement is None:
                        # Legacy AxGram accepted params in the sixth positional slot.
                        replacement = result.error
                    if value is None or type(replacement) is not type(value):
                        plugin.logger.warning("Ignored incompatible %s hook result", phase)
                        continue
                    value = replacement
                    changed = True
                    if result.strategy is HookStrategy.MODIFY_FINAL:
                        break
            except Exception:
                plugin.logger.exception("Plugin hook failed: %s", phase)
        if error_changed:
            return [False, None, error]
        return [False, value] if changed else None
    finally:
        hook_account.reset(account_token)


def _plugin_path(root, plugin_id):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,31}", plugin_id):
        raise ValueError("Invalid plugin ID")
    return Path(root) / (plugin_id + ".plugin")


def inspect(source):
    metadata = read_metadata(source)
    _plugin_path(".", metadata["__id__"])
    return json.dumps(metadata)


def install(root, source, origin=""):
    if not _runtime(root).get("unknown_sources"):
        raise PermissionError("Installation from unknown sources is disabled")
    metadata = json.loads(inspect(source))
    path = _plugin_path(root, metadata["__id__"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ValueError("A plugin with this ID is already installed")
    origin_path = path.with_suffix(".origin")
    if origin:
        _write(origin_path, origin.encode("utf-8"))
    else:
        origin_path.unlink(missing_ok=True)
    _write(path, source.encode("utf-8"))


def _write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        pending = output.name
        try:
            output.write(contents)
            output.close()
            os.replace(pending, path)
        finally:
            if os.path.exists(pending):
                os.unlink(pending)


def _runtime_path(root):
    return Path(root) / "runtime.json"


def _save_runtime(root, state):
    _write(_runtime_path(root), json.dumps(state).encode("utf-8"))


def _runtime(root):
    reset = Path(root) / "disable-on-start"
    if reset.is_file():
        try:
            state = json.loads(_runtime_path(root).read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                state = {}
        except (OSError, ValueError, RecursionError):
            state = {}
        state.update(enabled=False, enabled_plugins=[], safe_mode=False)
        state.pop("loading", None)
        state.pop("interrupted_plugin", None)
        _save_runtime(root, state)
        reset.unlink(missing_ok=True)
        return state
    try:
        state = json.loads(_runtime_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": False, "safe_mode": False}
    if state.get("loading") and str(root) not in _loading_roots:
        state["interrupted_plugin"] = state.pop("loading")
        _rollback(_plugin_path(root,state["interrupted_plugin"]))
        state["safe_mode"] = True
        _save_runtime(root, state)
    return state


def runtime_status(root):
    return json.dumps({"static_analysis": True, "art_preview": ax_native_ui.available(), **_runtime(root), "python_version": platform.python_version()})


def prepare_plugin_file(encoded):
    return plugin_bundle.prepare(encoded)


def prepare_local_file(encoded, password=None):
    from elyxcore._install import prepare_local
    return json.dumps(prepare_local(encoded, password), ensure_ascii=False)


def _analysis_input(source, bundle):
    if not bundle:
        return source.encode("utf-8")
    import io, zipfile, base64
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for path, code in bundle["sources"].items():
            archive.writestr(zipfile.ZipInfo(path), code.encode("utf-8"))
        for path, encoded in bundle["assets"].items():
            if path.lower().endswith(".dex"):
                archive.writestr(zipfile.ZipInfo(path), base64.b64decode(encoded, validate=True))
    return stream.getvalue()


def _inspect_native(source, bundle, prior):
    try:
        from com.exteragram.messenger.plugins.analyzer import AnalyzerClient
        from org.telegram.messenger import ApplicationLoader
        data = _analysis_input(source, bundle)
        old = _analysis_input(*prior) if prior else None
        response = AnalyzerClient.inspect(ApplicationLoader.applicationContext, data, old)
        if response:
            return json.loads(str(response))
    except Exception:
        # Keep the independent AST report if Android cannot host the isolated service.
        pass
    return None


def inspect_for_install(root, source):
    metadata = json.loads(inspect(source))
    metadata["dex_code"] = _uses_dex(source)
    metadata["compatibility_gaps"] = _dependency_gaps(root, source)
    bundle = plugin_bundle.decode(source)
    if metadata.get("__dependencies__"):
        from elyxcore._install import dependency_status
        def read_installed(name):
            path = _plugin_path(root, name)
            if not path.is_file():
                return None
            provider = read_metadata(_channel_source(path, path.stat().st_size, installed=True))
            if provider["__id__"] != name:
                raise ValueError("Mismatched dependency")
            return provider.get("__version__", "1.0")
        metadata["required_plugins"] = dependency_status(metadata, bundle, _active, read_installed)
    if bundle:
        description = metadata.get("__description__", "")
        if "{" in description:
            from elyxcore.localization import _resolve_description
            metadata["__description__"] = _resolve_description(description, plugin_bundle.Assets(bundle).strings())
        metadata["modules"] = len(bundle["sources"])
        metadata["libraries"] = [f"{k} {v}" for k,v in bundle.get("included",{}).items()]
    if _runtime(root).get("static_analysis", True):
        report = analysis_report(bundle["sources"] if bundle else {"main.py": source}, metadata["dex_code"])
        prior = None
        installed_path = _plugin_path(root, metadata["__id__"])
        if installed_path.is_file():
            try:
                old = _channel_source(installed_path, installed_path.stat().st_size, installed=True)
                previous = plugin_bundle.decode(old)
                baseline = analysis_report(previous["sources"] if previous else {"main.py": old}, _uses_dex(old))
                prior = old, previous
                report["diff"] = compare_reports(report, baseline)
                report["incomplete"] |= baseline["incomplete"]
            except (OSError, ValueError, SyntaxError, RecursionError):
                report["incomplete"] = True
        report["native"] = _inspect_native(source, bundle, prior)
        metadata["analysis"] = report
    return json.dumps(metadata)


def inspect_local(root, source):
    meta = json.loads(inspect_for_install(root, source))
    path = _plugin_path(root, meta["__id__"])
    if path.exists():
        if path.with_suffix(".origin").exists():
            raise ValueError("Update this plugin from its original catalog")
        existing = path.read_bytes()
        current = read_metadata(existing.decode("utf8"))
        if current["__id__"] != meta["__id__"]:
            raise ValueError("Plugin ID mismatch")
        from packaging.version import Version
        old = current.get("__version__", "1.0")
        if Version(meta.get("__version__", "1.0")) <= Version(old):
            raise ValueError("Select a newer plugin version")
        meta["installed_version"] = old
        meta["installed_hash"] = hashlib.sha256(existing).hexdigest()
    return json.dumps(meta)


def update_local(root, source, digest):
    if not _runtime(root).get("unknown_sources"):
        raise PermissionError("Installation from unknown sources is disabled")
    meta = json.loads(inspect_local(root, source))
    if not digest or digest != meta.get("installed_hash"):
        raise ValueError("Plugin changed after preview")
    _stage_update(root, meta["__id__"], source, digest)


def _stage_update(root, key, source, digest):
    path = _plugin_path(root, key)
    previous = path.read_bytes()
    if hashlib.sha256(previous).hexdigest() != digest:
        raise ValueError("Plugin changed after preview")
    backup = path.with_suffix(".rollback")
    prefs = path.with_suffix(".json")
    if backup.exists():
        raise ValueError("Enable the pending update first")
    active = key in _active
    disable(key, root)
    try:
        import base64
        snapshot = {"source": previous.decode("utf8"),
                    "settings": base64.b64encode(prefs.read_bytes()).decode() if prefs.exists() else None}
        _write(backup, json.dumps(snapshot).encode())
        _write(path, source.encode("utf8"))
    except Exception:
        backup.unlink(missing_ok=True)
        if active:
            enable(root, key)
        raise
    _errors.pop(key, None)


def _rollback(path):
    import base64
    backup = path.with_suffix(".rollback")
    if not backup.is_file():
        return False
    snapshot = json.loads(backup.read_bytes())
    _write(path, snapshot["source"].encode("utf8"))
    prefs = path.with_suffix(".json")
    if snapshot["settings"] is None:
        prefs.unlink(missing_ok=True)
    else:
        _write(prefs, base64.b64decode(snapshot["settings"], validate=True))
    backup.unlink()
    return True


def revert_update(root, plugin_id):
    path = _plugin_path(root, plugin_id)
    if plugin_id in _active or not _rollback(path):
        raise ValueError("No pending update")
    _errors.pop(plugin_id, None)


def set_static_analysis(root, enabled):
    state = _runtime(root)
    state["static_analysis"] = enabled
    _save_runtime(root, state)


def _catalog_sources(root):
    try:
        return json.loads((Path(root) / "catalog.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def catalog_sources(root):
    return json.dumps(list(_catalog_sources(root).values()))


def catalog_open(root, url):
    repository = fetch_index(url)
    sources = _catalog_sources(root)
    sources[repository["url"]] = {
        "url": repository["url"], "name": repository["name"],
        "count": len(repository["plugins"]),
    }
    _write(Path(root) / "catalog.json", json.dumps(sources).encode("utf-8"))
    return json.dumps(repository)


def catalog_remove(root, url):
    sources = _catalog_sources(root)
    sources.pop(url, None)
    _write(Path(root) / "catalog.json", json.dumps(sources).encode("utf-8"))


def _version(value):
    value = value.strip()
    if not re.fullmatch(r"[vV]?[0-9]{1,9}(?:\.[0-9]{1,9}){0,7}", value):
        return ()
    parts = tuple(map(int, value.lstrip("vV").split(".")))
    return parts + (0,) * (8 - len(parts))


def _catalog_state(path, origin, version):
    try:
        installed = path.read_bytes()
    except FileNotFoundError:
        return "install", "", b""
    current = json.loads(inspect(installed.decode("utf-8"))).get("__version__", "1.0")
    try:
        same_source = path.with_suffix(".origin").read_text(encoding="utf-8") == origin
    except FileNotFoundError:
        same_source = False
    old, new = _version(current), _version(version)
    state = "update" if same_source and old and new and new > old else "installed"
    return state, current, installed


def catalog_status(root, repository_json):
    repository = json.loads(repository_json)
    for entry in repository["plugins"]:
        try:
            path = _plugin_path(root, entry["id"])
            state, current, _ = _catalog_state(path, repository["url"], entry["version"])
        except (ValueError, OSError, SyntaxError, RecursionError):
            state, current = "unavailable", ""
        entry.update(state=state, installed_version=current)
    return json.dumps(repository)


def catalog_inspect_install(root, origin, entry_json, password=None):
    if not _runtime(root).get("unknown_sources"):
        raise PermissionError("Installation from unknown sources is disabled")
    entry = json.loads(entry_json)
    if origin.startswith("https://t.me/") and "digest" in entry:
        from elyxcore._install import ArchiveEncryptionError
        raw = _channel_bytes(entry["channel_file"], entry["size"])
        if hashlib.sha256(raw).hexdigest() != entry["digest"]:
            raise ValueError("Channel archive changed")
        try:
            source = plugin_bundle.prepare_bytes(raw, password=password)
        except ArchiveEncryptionError:
            return json.dumps({"password_required": True, "retry": bool(password)})
        identity = json.loads(inspect(source))
        entry = dict(id=identity["__id__"], version=identity.get("__version__", "1.0"))
    else:
        source, _ = _read_catalog_plugin(origin, entry)
    state, current, installed = _catalog_state(_plugin_path(root, entry["id"]), origin, entry["version"])
    if state == "installed":
        raise ValueError("There is no newer version from the original source")
    metadata = json.loads(inspect_for_install(root, source))
    return json.dumps({"source": source, "metadata": metadata, "installed_version": current,
                       "installed_sha256": hashlib.sha256(installed).hexdigest() if installed else ""})


def _read_catalog_plugin(origin, entry):
    source = (_channel_source(entry["channel_file"], entry["size"])
              if origin.startswith("https://t.me/") else fetch_plugin(entry))
    metadata = json.loads(inspect(source))
    if metadata["__id__"] != entry["id"] or metadata.get("__version__", "1.0") != entry["version"]:
        raise ValueError("Plugin ID or version does not match the catalog")
    return source, metadata


def catalog_read_source(origin, entry_json):
    source, metadata = _read_catalog_plugin(origin, json.loads(entry_json))
    return json.dumps({"source": plugin_bundle.display(source), "metadata": metadata})


def installed_read_source(root, plugin_id):
    path = _plugin_path(root, plugin_id)
    source = _channel_source(path, path.stat().st_size, installed=True)
    metadata = json.loads(inspect(source))
    if metadata["__id__"] != plugin_id:
        raise ValueError("Plugin ID differs from its installed file")
    return json.dumps({"source": plugin_bundle.display(source), "metadata": metadata})


def installed_compatibility(root, plugin_id):
    path = _plugin_path(root, plugin_id)
    return json.dumps(_dependency_gaps(root, _channel_source(path, path.stat().st_size, installed=True)))


def _dependency_gaps(root, source):
    # Traverse each installed provider once, without importing any plugin.
    missing, providers, visiting, checked = set(), {}, set(), set()

    def visit(text, declared):
        key = declared["__id__"]
        if key in visiting:
            missing.add("Cyclic plugin dependency: " + key)
            return
        if key in checked:
            return
        visiting.add(key)
        exports, versions = {}, {}
        for dep in declared.get("__dependencies__", ()):
            if not dep.isidentifier():
                continue
            if dep not in providers:
                try:
                    path = _plugin_path(root, dep)
                    provider = _channel_source(path, path.stat().st_size, installed=True)
                    meta = read_metadata(provider)
                    if meta["__id__"] != dep:
                        continue
                    providers[dep] = (provider, meta, _provider_exports(provider))
                except (ValueError, SyntaxError, OSError, KeyError):
                    continue
            provider, meta, (symbols, modules) = providers[dep]
            exports[dep] = symbols
            exports.update(modules)
            versions[dep] = meta.get("__version__")
            visit(provider, meta)
        bundle = plugin_bundle.decode(text)
        local = set()
        preview = declared
        try:
            rows = plugin_packages.resolve(declared.get("__requirements__",()),bundle)
            local.update(module for row in rows for module in row[5])
            preview = dict(declared, __requirements__=[])
        except ValueError:
            pass
        missing.update(compatibility_gaps(text, exports.keys(), exports=exports, versions=versions,
                                          declared=preview, local=local))
        limits = bundle.get("versions",{}) if bundle else declared.get("dependency_versions",{})
        for dep,minimum in limits.items():
            if dep in versions:
                issue = version_problem(dep, minimum, versions[dep])
                if issue:
                    missing.add(issue)
        if bundle:
            local |= {"elyx"} | {n.split("/")[0].removesuffix(".py") for n in bundle["sources"]}
            for code in bundle["sources"].values():
                missing.update(compatibility_gaps(code, exports.keys(), exports=exports, versions=versions,
                                                  declared={"__id__":key}, local=local))
        visiting.remove(key)
        checked.add(key)

    visit(source, read_metadata(source))
    return sorted(missing)


def _provides_quanta_ui(source):
    return {"MultiSelector", "BottomSheet"} <= _provider_exports(source)[1].get("ui.quanta", set())


def _provider_exports(source):
    modules = {}
    tree = ast.parse(source)
    symbols = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)
        elif isinstance(node, ast.Assign):
            symbols.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            symbols.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            symbols.update(a.asname or a.name.split(".")[0] for a in node.names)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Subscript)
                    and isinstance(target.value.value, ast.Attribute)
                    and target.value.value.attr == "modules"
                    and getattr(target.value.value.value, "id", None) == "sys"
                    and isinstance(target.value.slice, ast.Constant)
                    and isinstance(target.value.slice.value, str)):
                name = target.value.slice.value
                if "." in name:
                    modules.setdefault(name, set()).add(target.attr)
    return symbols, modules


def catalog_update(root, origin, source, expected_sha256):
    if not _runtime(root).get("unknown_sources"):
        raise PermissionError("Installation from unknown sources is disabled")
    metadata = json.loads(inspect(source))
    plugin_id = metadata["__id__"]
    path = _plugin_path(root, plugin_id)
    state, _, installed = _catalog_state(path, origin, metadata.get("__version__", "1.0"))
    if state != "update" or hashlib.sha256(installed).hexdigest() != expected_sha256:
        raise ValueError("Installed plugin changed. Refresh the catalog and check again.")
    _stage_update(root, plugin_id, source, expected_sha256)


def _channel_source(path, size, installed=False):
    return plugin_bundle.prepare_bytes(_channel_bytes(path, size), installed=installed)


def _channel_bytes(path, size):
    if type(size) is not int or not 0 < size <= 2_000_000:
        raise ValueError("Unsupported plugin file size")
    with open(path, "rb") as plugin:
        data = plugin.read(size + 1)
    if len(data) != size:
        raise ValueError("The Telegram plugin file is incomplete")
    return data


def catalog_open_channel(root, username, name, candidates_json, missing, previous="", next_offset=0):
    url = "https://t.me/" + username
    from elyxcore._install import ArchiveEncryptionError
    import unicodedata
    entries = {}
    locked = {}
    unavailable = []
    if previous:
        page = json.loads(previous)
        if page.get("url") != url or page.get("kind") != "telegram":
            raise ValueError("Cannot merge different channels")
        cursor = page.get("next_offset", 0)
        if next_offset and not 0 < next_offset < cursor:
            raise ValueError("Channel cursor did not advance")
        entries = {item["id"]: item for item in page["plugins"]}
        locked.update((row["digest"], row) for row in page.get("locked", []))
        missing += page.get("missing", 0)
        unavailable.extend(page.get("unavailable", []))
    candidates = sorted(json.loads(candidates_json), key=lambda entry: entry["date"], reverse=True)
    for item in candidates:
        try:
            raw = _channel_bytes(item["file"], item["size"])
            source = plugin_bundle.prepare_bytes(raw)
            metadata = json.loads(inspect(source))
        except ArchiveEncryptionError:
            digest = hashlib.sha256(raw).hexdigest()
            file_name = "".join(c for c in item.get("name", "") if not unicodedata.category(c).startswith("C"))
            locked.setdefault(digest, dict(channel_file=item["file"], size=item["size"],
                                          digest=digest, name=file_name[:100] or "Elyx"))
            continue
        except Exception as error:
            # One invalid archive or expired download must not discard the entire page.
            if isinstance(error, MemoryError):
                raise
            if item.get("post", 0) > 0:
                label = "".join(c for c in item.get("name", "") if not unicodedata.category(c).startswith("C"))
                unavailable.append(dict(post=item["post"], name=label[:100] or "Plugin"))
            missing += 1
            continue
        plugin_id = metadata["__id__"]
        stamp = datetime.fromtimestamp(item["date"], timezone.utc).isoformat()
        if plugin_id not in entries or stamp > entries[plugin_id]["updated_at"]:
            entries[plugin_id] = {
                "id": plugin_id, "name": metadata["__name__"], "version": metadata.get("__version__", "1.0"),
                "description": metadata.get("__description__", ""), "author": metadata.get("__author__", ""),
                "category": metadata.get("__category__", []),
                "updated_at": stamp, "dex_code": _uses_dex(source),
                "requires_xposed": embedded_xposed(source),
                "channel_file": item["file"], "size": item["size"],
            }
    sources = _catalog_sources(root)
    sources[url] = {"url": url, "name": name, "count": len(entries), "kind": "telegram"}
    _write(Path(root) / "catalog.json", json.dumps(sources).encode("utf-8"))
    return json.dumps({"url": url, "homepage": url, "name": name, "plugins": list(entries.values()),
                       "kind": "telegram", "locked": list(locked.values()),
                       "missing": missing, "unavailable": unavailable, "next_offset": next_offset})


def set_developer_mode(root, enabled):
    state = _runtime(root)
    state["developer_mode"] = enabled
    _save_runtime(root, state)


def set_compact_view(root, enabled):
    state = _runtime(root)
    state["compact_view"] = enabled
    _save_runtime(root, state)


def set_unknown_sources(root, enabled):
    state = _runtime(root)
    state["unknown_sources"] = enabled
    _save_runtime(root, state)


def _unload_all():
    for plugin_id in reversed(list(_active)):
        try:
            disable(plugin_id)
        except Exception:
            logging.getLogger(__name__).exception("Plugin unload failed: %s", plugin_id)
    if not _active and "elyxcore._engine" in sys.modules:
        sys.modules["elyxcore._engine"]._stop()


def set_engine_enabled(root, enabled):
    state = _runtime(root)
    state["enabled"] = enabled
    _save_runtime(root, state)
    if not enabled:
        _unload_all()
    elif not state.get("safe_mode"):
        _restore_enabled(root)


def set_safe_mode(root, enabled):
    state = _runtime(root)
    state["safe_mode"] = enabled
    if not enabled:
        interrupted = state.pop("interrupted_plugin", None)
        if interrupted:
            # Restoring a dependent would immediately load the failed library again.
            remaining = []
            for plugin_id in state.get("enabled_plugins", []):
                try:
                    pending = _dependency_order(root, plugin_id)
                except (ValueError, OSError, SyntaxError, RecursionError) as error:
                    _errors[plugin_id] = str(error)
                    continue
                if all(key != interrupted for key, *_ in pending):
                    remaining.append(plugin_id)
            state["enabled_plugins"] = remaining
    _save_runtime(root, state)
    if enabled:
        _unload_all()
    elif state.get("enabled"):
        _restore_enabled(root)


def _uses_dex(source):
    return ("DexClassLoader" in source or "PathClassLoader" in source
            or source.startswith(plugin_bundle.MARK) and ".dex" in source)


def plugins(root):
    pins = set(_runtime(root).get("pinned", []))
    result = []
    for path in sorted(Path(root).glob("*.plugin")):
        try:
            source = path.read_text(encoding="utf-8")
            metadata = json.loads(inspect(source))
            metadata["dex_code"] = _uses_dex(source)
            metadata["requires_xposed"] = embedded_xposed(source)
            if metadata["__id__"] != path.stem:
                raise ValueError("Plugin ID differs from its installed file")
        except (ValueError, OSError, SyntaxError, RecursionError) as error:
            metadata = {"__id__": path.stem, "__name__": path.stem, "broken": True,
                        "error": str(error) or type(error).__name__}
        plugin = _active.get(metadata["__id__"])
        metadata.setdefault("error", _errors.get(metadata["__id__"], ""))
        metadata["enabled"] = plugin is not None
        metadata["pinned"] = metadata["__id__"] in pins
        metadata["can_revert"] = path.with_suffix(".rollback").is_file()
        try:
            metadata["origin"] = path.with_suffix(".origin").read_text(encoding="utf-8")
        except FileNotFoundError:
            metadata["origin"] = ""
        metadata["has_settings"] = plugin is not None and type(plugin).create_settings is not BasePlugin.create_settings
        metadata["menu"] = [{"id": key, "title": item.text, "long_click": callable(item.on_long_click)}
                            for key, item in sorted(getattr(plugin, "_menu", {}).items(),
                                                    key=lambda entry: -entry[1].priority)
                            if item.menu_type.value in ("main_menu", "drawer_menu") and _menu_visible(item, None, None, None)]
        result.append(metadata)
    result.sort(key=lambda metadata: not metadata["pinned"])
    return json.dumps(result)


def set_pinned(root, plugin_id, pinned):
    if not _plugin_path(root, plugin_id).is_file():
        raise ValueError("Plugin is no longer installed")
    state = _runtime(root)
    pins = set(state.get("pinned", []))
    if pinned:
        pins.add(plugin_id)
    else:
        pins.discard(plugin_id)
    state["pinned"] = sorted(pins)
    _save_runtime(root, state)


def _set_plugin_enabled(root, plugin_id, enabled):
    state = _runtime(root)
    plugins = state.get("enabled_plugins", [])
    if enabled and plugin_id not in plugins:
        plugins.append(plugin_id)
    elif not enabled and plugin_id in plugins:
        plugins.remove(plugin_id)
    state["enabled_plugins"] = plugins
    _save_runtime(root, state)


def enable(root, plugin_id):
    state = _runtime(root)
    if not state.get("enabled") or state.get("safe_mode"):
        raise RuntimeError("The plugin system is disabled or in safe mode")
    if str(root) in _loading_roots:
        raise RuntimeError("Plugin loading is already in progress")
    if plugin_id in _active:
        _set_plugin_enabled(root, plugin_id, True)
        return
    activated = []
    pending = []
    try:
        prepared = {}
        pending = _dependency_order(root, plugin_id, prepared=prepared)
        if ax_native_ui.available():
            for key, _, source, _, _ in pending:
                if key != plugin_id and _uses_dex(source):
                    raise ValueError("Enable DEX dependency separately: " + key)
        for key, path, source, dependencies, expose in pending:
            if source.startswith(plugin_bundle.MARK) and ".dex" in source and not ax_native_ui.available():
                raise ValueError("Android preview required for DEX assets")
            state["loading"] = key
            _save_runtime(root, state)
            _loading_roots.add(str(root))
            try:
                _load_plugin(path, key, source, dependencies, expose, prepared.pop(key,None))
            finally:
                _loading_roots.discard(str(root))
            activated.append(key)
            _errors.pop(key, None)
    except Exception as error:
        _errors[plugin_id] = str(error) or type(error).__name__
        state["enabled_plugins"] = [item for item in state.get("enabled_plugins", []) if item != plugin_id]
        for key in reversed(activated):
            try:
                disable(key)
            except Exception:
                logging.getLogger(__name__).exception("Could not roll back plugin %s", key)
        failed = state.get("loading") if pending else plugin_id
        for key in dict.fromkeys((failed, plugin_id)):
            if key and _rollback(_plugin_path(root, key)):
                _errors[plugin_id] += " (previous version restored: " + key + ")"
        raise
    else:
        for key in activated:
            _plugin_path(root,key).with_suffix(".rollback").unlink(missing_ok=True)
        enabled = state.setdefault("enabled_plugins", [])
        # No unattended DEX startup in experimental builds, including after updates.
        transient = {key for key, _, source, _, _ in pending
                     if ax_native_ui.available() and _uses_dex(source)}
        enabled[:] = [key for key in enabled if key not in transient]
        enabled.extend(key for key in activated if key not in enabled and key not in transient)
    finally:
        state.pop("loading", None)
        _save_runtime(root, state)


def package_prompt(root, plugin_id, approved=None):
    """Preview is offline and never publishes modules. Bind consent to the source graph."""
    import hashlib
    rows = {}
    pending = _dependency_order(root, plugin_id, rows)
    fingerprint = hashlib.sha256()
    for key, _, source, *_ in pending:
        fingerprint.update(hashlib.sha256(source.encode()).digest())
    downloads = [r for r in rows.values() if plugin_packages.cached(root,r) is None]
    for row in downloads:
        fingerprint.update(row[3].encode())
    token = fingerprint.hexdigest()
    if approved is not None:
        if approved != token:
            raise ValueError("Plugin changed. Try enabling again.")
        plugin_packages.download(root, downloads)
        return
    return json.dumps(dict(token=token, packages=[r[0]+" "+r[1] for r in downloads],
                           size=sum(r[4] for r in downloads)))


def _dependency_order(root, plugin_id, preview=None, *, prepared=None):
    ordered = {}
    visiting = []
    active_exports = set()

    def visit(key, expose=False):
        if expose and not key.isidentifier():
            raise ValueError("Plugin dependency needs a Python module name: " + key)
        if key in visiting:
            raise ValueError("Cyclic plugin dependency: " + " -> ".join([*visiting, key]))
        if key in _active:
            if expose:
                active_exports.add(key)
            return
        if key in ordered:
            return
        path = _plugin_path(root, key)
        if not path.is_file():
            raise ValueError("Install plugin dependency: " + key)
        source = _channel_source(path, path.stat().st_size, installed=True)
        declared = read_metadata(source)
        if embedded_xposed(source):
            raise ValueError("Xposed / XC_MethodHook")
        if declared["__id__"] != key:
            raise ValueError("Plugin ID differs from its installed file")
        dependencies = tuple(dict.fromkeys(declared.get("__dependencies__", ())))
        visiting.append(key)
        bundle = plugin_bundle.decode(source)
        rows = plugin_packages.resolve(declared.get("__requirements__",()),bundle)
        if preview is not None:
            preview.update((r[3],r) for r in rows)
        elif rows:
            merged = plugin_packages.attach(root,rows,bundle,[key,*dependencies])
            if prepared is not None:
                prepared[key] = merged
        for dependency in dependencies:
            visit(dependency, expose=True)
            limits = bundle.get("versions",{}) if bundle else declared.get("dependency_versions",{})
            minimum = limits.get(dependency)
            if minimum:
                version = (_active[dependency].version if dependency in _active
                           else read_metadata(ordered[dependency][2]).get("__version__"))
                issue = version_problem(dependency, minimum, version)
                if issue:
                    raise ValueError(f"Requires {issue} (installed: {version or 'unknown'})")
        visiting.pop()
        ordered[key] = (key, path, source, dependencies, expose)

    visit(plugin_id)
    # Do not publish active providers until the whole dependency graph is valid.
    for key in sorted(active_exports) if preview is None else ():
        _expose_module(key, _active[key]._plugin_module)
    return list(ordered.values())


def _expose_module(key, module):
    existing = sys.modules.get(key)
    if existing is not module and (existing is not None or importlib.util.find_spec(key) is not None):
        raise ValueError("Plugin dependency conflicts with Python module: " + key)
    sys.modules[key] = module


def _restore_enabled(root):
    state = _runtime(root)
    if not state.get("enabled") or state.get("safe_mode"):
        return
    for plugin_id in state.get("enabled_plugins", []):
        try:
            if ax_native_ui.available() and _uses_dex(_plugin_path(root, plugin_id).read_text(encoding="utf-8")):
                _set_plugin_enabled(root, plugin_id, False)
                continue
            enable(root, plugin_id)
        except Exception:
            logging.getLogger(__name__).exception("Could not restore plugin %s", plugin_id)


def dispatch_app_event(root, event_name):
    event = AppEvent(event_name)
    if event is AppEvent.START:
        _restore_enabled(root)
    for plugin in list(_active.values()):
        _notify_app_event(plugin, event)
    if event is AppEvent.STOP:
        _unload_all()


def _notify_app_event(plugin, event):
    try:
        with lifecycle.plugin_context(getattr(plugin, "_plugin_id", None)):
            plugin.on_app_event(event)
    except Exception:
        plugin.logger.exception("Application event failed: %s", event.value)


def _load_plugin(path, plugin_id, source, dependencies, expose, merged):
    module = ModuleType("ax_plugin_" + plugin_id)
    module.__file__ = str(path)
    namespace = vars(module)
    sys.modules[module.__name__] = module
    owns_quanta = plugin_id == "quantahut" and "ui.quanta" not in sys.modules
    try:
        if expose or plugin_id.isidentifier() and sys.modules.get(plugin_id) is None and importlib.util.find_spec(plugin_id) is None:
            _expose_module(plugin_id, module)
        try:
            lifecycle.begin(plugin_id)
            with lifecycle.plugin_context(plugin_id):
                namespace["__extera_plugin_scope__"] = lifecycle.capture_scope()
                _start_plugin(path, plugin_id, source, module, dependencies, merged)
        finally:
            if owns_quanta:
                module._ax_quanta_ui = sys.modules.get("ui.quanta")
    except BaseException:
        _remove_plugin_module(plugin_id, module)
        raise


def _remove_plugin_module(plugin_id, module):
    env = vars(module).get("_ax_environment")
    if isinstance(env, plugin_bundle.Environment):
        from elyxcore._plugin_engine import engine
        engine.unloadPlugin(plugin_id, env)
    scope = vars(module).get("__extera_plugin_scope__")
    if scope is not None:
        scope.close()
        proxy = sys.modules.get("extera_utils._class_proxy")
        if proxy is not None:
            try:
                proxy.release_plugin(plugin_id)
            except Exception:
                import logging
                logging.exception("Failed to release Java peers for %s", plugin_id)
        lifecycle.discard(scope)
        from log_utils import _reset_plugin_logger
        _reset_plugin_logger(plugin_id)
    if plugin_id == "quantahut":
        ui_module = getattr(module, "_ax_quanta_ui", None)
        if ui_module is not None and sys.modules.get("ui.quanta") is ui_module:
            del sys.modules["ui.quanta"]
            ui = sys.modules.get("ui")
            if ui is not None and vars(ui).get("quanta") is ui_module:
                del ui.quanta
    for name in (plugin_id, "ax_plugin_" + plugin_id):
        if sys.modules.get(name) is module:
            del sys.modules[name]


def _start_plugin(path, plugin_id, source, module, dependencies, merged):
    namespace = vars(module)
    namespace["__builtins__"] = dict(vars(builtins), __import__=_plugin_import)
    data = plugin_bundle.decode(source)
    declared = read_metadata(source)
    if merged is not None:
        if data:
            data = merged
        else:
            namespace["__id__"] = plugin_id
            env = module._ax_environment = plugin_bundle.Environment(merged,namespace,_plugin_import)
            namespace["__builtins__"]["__import__"] = env.import_module
    if data:
        namespace.update(declared)
        from elyxcore._engine import _setup
        engine = _setup()
        plugin = engine.loadPlugin(plugin_id, module, data, _plugin_import)
    else:
        exec(_compile_plugin(source, str(path), plugin_id, namespace), namespace)
        classes = {obj for obj in namespace.values()
                   if isinstance(obj, type) and issubclass(obj, BasePlugin)
                   and obj.__module__ == namespace["__name__"]}
        if len(classes) != 1:
            raise ValueError("A plugin must declare exactly one BasePlugin subclass")
        plugin = classes.pop()()
    import weakref
    plugin._ax_engine = engine if data else None
    plugin._ax_sdk_path = str(path)
    plugin._plugin_id = plugin_id
    namespace["__extera_plugin_scope__"].ax_instance = weakref.ref(plugin)
    plugin._lifecycle = namespace["__extera_plugin_scope__"]
    plugin.id = plugin_id
    if not data:
        plugin.author = namespace.get("__author__", "")
        plugin.description = namespace.get("__description__", "")
        plugin.icon = namespace.get("__icon__")
        plugin.min_version = namespace.get("__min_version__", "")
        plugin.name = namespace.get("__name__", plugin_id)
        plugin.version = namespace.get("__version__", "")
    plugin.requirements = declared.get("__requirements__", [])
    plugin._plugin_module = module
    plugin._plugin_dependencies = dependencies
    plugin._hook_state_changed = _publish_hook_state
    plugin._refresh_settings = lambda: _reload_visible_settings(plugin_id)
    preferences = path.with_suffix(".json")
    plugin._preferences = json.loads(preferences.read_text(encoding="utf-8")) if preferences.exists() else {}
    plugin._save_preferences = lambda values: _write(preferences, json.dumps(values, allow_nan=False).encode("utf-8"))
    from intents import loading_plugin
    try:
        with loading_plugin(plugin):
            plugin.on_plugin_load()
    except BaseException:
        try:
            BasePlugin._invoke_plugin_unload(plugin)
        except Exception:
            plugin.logger.exception("Cleanup after failed load")
        finally:
            with BasePlugin._settings_lock(plugin):
                plugin._ax_preferences_closed = True
            ax_native_ui.close(plugin)
        raise
    plugin.initialized = plugin.enabled = True
    _active[plugin_id] = plugin
    _publish_hook_state()


class _LegacyClassAccess(ast.NodeTransformer):
    def visit_Attribute(self, node):
        self.generic_visit(node)
        lookup = node.value
        if node.attr != "TYPE" or not isinstance(lookup, ast.Call) or len(lookup.args) != 1:
            return node
        name = lookup.args[0]
        if not isinstance(name, ast.Constant) or name.value not in (
                "java.lang.Boolean", "java.lang.Byte", "java.lang.Character", "java.lang.Double",
                "java.lang.Float", "java.lang.Integer", "java.lang.Long", "java.lang.Short", "java.lang.Void"):
            return node
        if ((isinstance(lookup.func, ast.Name) and lookup.func.id == "find_class")
                or (isinstance(lookup.func, ast.Attribute) and lookup.func.attr == "_get_class")):
            return ast.copy_location(ast.Call(func=ast.Name(id="_ax_legacy_type", ctx=ast.Load()),
                                              args=[lookup], keywords=[]), node)
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "getClass"
                and not node.args and not node.keywords):
            adapted = ast.Call(func=ast.Name(id="_ax_legacy_get_class", ctx=ast.Load()),
                               args=[node.func.value], keywords=[])
            return ast.copy_location(adapted, node)
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "getDeclaredConstructor"
                and not node.keywords):
            adapted = ast.Call(func=ast.Name(id="_ax_legacy_constructor", ctx=ast.Load()),
                               args=[node.func.value, *node.args], keywords=[])
            return ast.copy_location(adapted, node)
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "getDeclaredMethod" and not node.keywords):
            adapted = ast.Call(func=ast.Name(id="_ax_legacy_method", ctx=ast.Load()),
                               args=[node.func.value, *node.args], keywords=[])
            return ast.copy_location(adapted, node)
        return node


class _UiTweaksLogAccess(ast.NodeTransformer):
    def visit_Attribute(self, node):
        if (node.attr == "get_setting" and isinstance(node.value, ast.Name)
                and node.value.id == "uitweaks_plugin_instance"):
            node.value = ast.copy_location(ast.Call(func=node.value, args=[], keywords=[]), node.value)
        return self.generic_visit(node)


def _legacy_get_class(value):
    from java.lang import Class

    return value if isinstance(value, Class) else value.getClass()


def _legacy_type(value):
    return _legacy_get_class(value).getField("TYPE").get(None)


def _legacy_constructor(owner, *parameters):
    if str(owner.getName()) == "org.telegram.ui.Components.MessagePreviewView" and len(parameters) == 9:
        from hook_utils import find_class

        # The glass renderer added a new third parameter to this constructor.
        renderer = find_class("org.telegram.ui.Components.blur3.BlurredBackgroundDrawableViewFactory")
        if renderer is not None:
            return owner.getDeclaredConstructor(*parameters[:2], renderer, *parameters[2:])
    return owner.getDeclaredConstructor(*parameters)


def _legacy_method(owner, name, *parameters):
    if name == "onDestroy" and not parameters and str(owner.getName()) == "org.telegram.ui.DialogsActivity":
        return owner.getDeclaredMethod("onFragmentDestroy")
    if (name == "processOnClickOrPress" and str(owner.getName()) == "org.telegram.ui.ProfileActivity"
            and len(parameters) == 5
            and str(parameters[-1].getName()) == "boolean"):
        return owner.getDeclaredMethod(name, *parameters[:-1])
    if (name == "forwardMessages" and str(owner.getName()) == "org.telegram.ui.ChatActivity"
            and len(parameters) in (6, 7)):
        from hook_utils import find_class

        suggestion = find_class("org.telegram.messenger.MessageSuggestionParams")
        if suggestion is not None:
            if len(parameters) == 7:
                # The explicit-recipient overload replaced the old hideCaption argument
                # with payStars. The callback adapter exposes the old recipient slot.
                return owner.getDeclaredMethod(name, *parameters[:2], *parameters[3:],
                                                   parameters[-1], suggestion)
            return owner.getDeclaredMethod(name, *parameters, parameters[-1], suggestion)
    return owner.getDeclaredMethod(name, *parameters)


def _compile_plugin(source, filename, plugin_id, namespace):
    if plugin_id in {"quantahut", "ui_tweaks"}:
        # These plugins mix Class values and Java instances at reflection call sites.
        namespace["_ax_legacy_get_class"] = _legacy_get_class
        namespace["_ax_legacy_type"] = _legacy_type
        namespace["_ax_legacy_constructor"] = _legacy_constructor
        namespace["_ax_legacy_method"] = _legacy_method
        tree = _LegacyClassAccess().visit(ast.parse(source, filename))
        if plugin_id == "ui_tweaks":
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name == "uitweaks_log":
                    # Some versions call get_setting on the weak reference itself.
                    _UiTweaksLogAccess().visit(node)
        source = ast.fix_missing_locations(tree)
    return compile(source, filename, "exec")


def _reload_visible_settings(plugin_id):
    try:
        from one.axgram.core.settings import AxPluginRuntime
    except ImportError:
        return
    AxPluginRuntime.refreshVisibleSettings(plugin_id)


def _plugin_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level == 0 and name == "org.telegram.messenger" and "CodeHighlighting" in (fromlist or ()):
        from org.telegram.utils.code.highlight import CodeHighlighting
        others = tuple(key for key in fromlist if key != "CodeHighlighting")
        imports = ModuleType(name)
        imports.CodeHighlighting = CodeHighlighting
        if others:
            original = builtins.__import__(name, globals, locals, others, level)
            imports.__getattr__ = lambda key: getattr(original, key)
        return imports
    module = builtins.__import__(name, globals, locals, fromlist, level)
    if level != 0 or name != "java" or not {"dynamic_proxy", "jclass"}.intersection(fromlist or ()):
        return module

    def compatible_jclass(class_name):
        if class_name.startswith("org.telegram.messenger.CodeHighlighting"):
            class_name = class_name.replace("org.telegram.messenger.", "org.telegram.utils.code.highlight.", 1)
        if class_name == "androidx.media3.common.util.Consumer":
            class_name = "com.google.android.exoplayer2.util.Consumer"
        return module.jclass(class_name)

    def compatible_proxy(*interfaces):
        from java.lang import Class

        converted = [module.jclass(str(interface.getName())) if isinstance(interface, Class) else interface
                     for interface in interfaces]
        return module.dynamic_proxy(*converted)

    imports = ModuleType("java")
    imports.dynamic_proxy = compatible_proxy
    imports.jclass = compatible_jclass
    imports.__getattr__ = lambda key: getattr(module, key)
    return imports


def disable(plugin_id, root=None):
    dependents = [key for key, plugin in list(_active.items())
                  if plugin_id in getattr(plugin, "_plugin_dependencies", ())]
    if dependents:
        raise ValueError("Disable dependent plugins first: " + ", ".join(dependents))
    if root is not None:
        _set_plugin_enabled(root, plugin_id, False)
    plugin = _active.pop(plugin_id, None)
    if plugin is not None:
        plugin.enabled = plugin.initialized = False
        try:
            try:
                _publish_hook_state()
            finally:
                try:
                    ax_native_ui.close(plugin)
                finally:
                    try:
                        if getattr(plugin, "_lifecycle", None) is not None:
                            plugin._lifecycle.close()
                    finally:
                        BasePlugin._invoke_plugin_unload(plugin)
        except Exception as error:
            _errors[plugin_id] = str(error) or type(error).__name__
            raise
        finally:
            if isinstance(plugin, BasePlugin):
                with BasePlugin._settings_lock(plugin):
                    plugin._ax_preferences_closed = True
            if hasattr(plugin, "_plugin_module"):
                _remove_plugin_module(plugin_id, plugin._plugin_module)


def reload_plugin(root, plugin_id):
    state = _runtime(root)
    if not state.get("developer_mode") or not state.get("enabled") or state.get("safe_mode"):
        raise PermissionError("Plugin reload is unavailable")
    if plugin_id not in _active:
        raise ValueError("Enable the plugin before reloading it")
    disable(plugin_id)
    enable(root, plugin_id)


def remove(root, plugin_id):
    disable(plugin_id, root)
    path = _plugin_path(root, plugin_id)
    set_pinned(root, plugin_id, False)
    path.unlink()
    path.with_suffix(".json").unlink(missing_ok=True)
    path.with_suffix(".origin").unlink(missing_ok=True)
    path.with_suffix(".rollback").unlink(missing_ok=True)
    _errors.pop(plugin_id, None)


def _plugin_callback(fn):
    @wraps(fn)
    def scoped(plugin_id, *args, **kwargs):
        with lifecycle.plugin_context(plugin_id):
            return fn(plugin_id, *args, **kwargs)
    return scoped


def _invoke_menu(item, values, long_click):
    callback = getattr(item, "on_long_click", None) if long_click else item.on_click
    return callback(values) if callable(callback) else ""


@_plugin_callback
def click(plugin_id, item_id, long_click=False):
    item = getattr(_active.get(plugin_id), "_menu", {}).get(item_id)
    if item is None or not _matches_menu(item.menu_type.value, "ax_navigation") or not _menu_visible(item, None, None, None):
        return ""
    value = _invoke_menu(item, {}, long_click)
    return value if isinstance(value, str) else ""


def _menu_context(extra, user, chat, message, account=None):
    values = {}
    if extra is not None:
        for key in ("fragment", "context", "account", "encryptedChat", "groupedMessages",
                    "chatFull", "userFull", "botInfo", "dialog_id"):
            value = extra.get(key)
            if value is not None:
                values[key] = value
    if account is not None:
        values["account"] = account
    if user is not None:
        values["user"] = user
        if hasattr(user, "id"):
            values.update(userId=user.id, dialog_id=user.id)
    if chat is not None:
        values["chat"] = chat
        if hasattr(chat, "id"):
            values.update(chatId=chat.id, dialog_id=-chat.id)
    if message is not None:
        values["message"] = message
        if hasattr(message, "getId"):
            values["message_id"] = message.getId()
        if hasattr(message, "getDialogId"):
            values["dialog_id"] = message.getDialogId()
    return values


def _menu_term(term, message, chat, user, values):
    # Only read known flags. Never evaluate plugin expressions as Python.
    if term in ("true", "false"):
        return term == "true"
    objects = {"chat": chat, "message": message, "user": user}
    objects.update(values)
    match = re.fullmatch(r"(account|userId|chatId|dialog_id|message_id|message\.getSenderId\(\)|user\.id|chat\.id)\s*(==|!=|>=|<=|>|<)\s*(-?\d+)L?", term)
    if match:
        name, op, number = match.groups()
        if name == "message.getSenderId()":
            value = message.getSenderId() if message is not None else None
        else:
            value = objects.get({"user.id": "userId", "chat.id": "chatId"}.get(name, name))
        if value is None:
            return False
        left, right = int(value), int(number)
        return {"==": left == right, "!=": left != right, ">": left > right,
                "<": left < right, ">=": left >= right, "<=": left <= right}[op]
    match = re.fullmatch(r"(chat|user|message|encryptedChat|groupedMessages|chatFull|userFull|botInfo|fragment|context|userId|chatId|dialog_id)\s*(==|!=)\s*null", term)
    if match:
        return (objects.get(match[1]) is None) == (match[2] == "==")
    match = re.fullmatch(r"([a-zA-Z.]+(?:\(\))?)(?:\s*(==|!=)\s*(true|false))?", term)
    if not match:
        raise ValueError("Invalid predicate")
    key = match[1]
    if key in {"chat.forum", "chat.megagroup", "chat.broadcast", "user.bot", "user.premium"}:
        obj, field = key.split(".")
        value = bool(getattr(objects[obj], field, False))
    elif key in {"message.isMusic()", "message.isVoice()", "message.isVideo()", "message.isGif()",
                 "message.isPhoto()", "message.isSticker()", "message.isRoundVideo()",
                 "message.isDocument()", "message.isOutOwner()"}:
        value = message is not None and bool(getattr(message, key[8:-2])())
    else:
        raise ValueError("Unsupported predicate")
    return value if not match[2] else (value == (match[3] == "true")) == (match[2] == "==")


def _menu_visible(item, message, chat, user, values=None):
    if not item.condition:
        return True
    if not isinstance(item.condition, str) or len(item.condition) > 1024:
        return False
    tokens = iter(re.split(r"(\|\||&&|!(?!=)|(?<![A-Za-z])\(|(?<!\()\))", item.condition))
    # Keep empty method argument lists together, including adjacent group closings.
    tokens = iter(x.strip() for x in tokens if x.strip())
    token = next(tokens, None)

    def accept(op):
        nonlocal token
        if token != op:
            return False
        token = next(tokens, None)
        return True

    def atom(depth, run):
        if depth > 24 or token is None:
            raise ValueError()
        if accept("!"):
            return not atom(depth + 1, run)
        if accept("("):
            result = expr(depth + 1, run)
            if not accept(")"):
                raise ValueError()
            return result
        term = token
        accept(term)
        return _menu_term(term, message if run else None, chat if run else None, user if run else None, (values or {}) if run else {})

    def group(depth, run):
        result = atom(depth, run)
        while accept("&&"):
            result = atom(depth, run and result) and result
        return result

    def expr(depth, run):
        result = group(depth, run)
        while accept("||"):
            result = group(depth, run and not result) or result
        return result

    try:
        return expr(0, True) and token is None
    except Exception:
        return False


def _matches_menu(actual, requested):
    # AxGram 13 has a single navigation popup for the two upstream surfaces.
    return actual in ("main_menu", "drawer_menu") if requested == "ax_navigation" else actual == requested


def menu_entries(menu_type, user=None, chat=None, message=None, extra=None):
    values = _menu_context(extra, user, chat, message)
    entries = [(plugin_id, item_id, item)
               for plugin_id, plugin in list(_active.items())
               for item_id, item in getattr(plugin, "_menu", {}).copy().items()
               if _matches_menu(item.menu_type.value, menu_type) and _menu_visible(item, message, chat, user, values)]
    entries.sort(key=lambda entry: -entry[2].priority)
    return json.dumps([{"plugin": plugin_id, "item": item_id, "title": item.text, "subtext": str(item.subtext or ""),
                        "icon": str(item.icon or ""), "long_click": callable(item.on_long_click)}
                       for plugin_id, item_id, item in entries])


@_plugin_callback
def click_context_menu(plugin_id, item_id, menu_type, fragment, context, account, user, chat, message, long_click=False, extra=None):
    plugin = _active.get(plugin_id)
    item = getattr(plugin, "_menu", {}).get(item_id)
    values = _menu_context(extra, user, chat, message, account)
    values.update(context=context, fragment=fragment)
    if item is None or not _matches_menu(item.menu_type.value, menu_type) or not _menu_visible(item, message, chat, user, values):
        return ""
    token = hook_account.set(account)
    try:
        result = _invoke_menu(item, values, long_click)
        return result if isinstance(result, str) else ""
    finally:
        hook_account.reset(token)


@_plugin_callback
def settings(plugin_id, path_json="[]"):
    plugin = _active[plugin_id]
    path = json.loads(path_json)
    rows = [row for row in plugin.create_settings() if row is not None]
    for index in path:
        row = rows[index]
        if not isinstance(row, (Text, Custom)) or not callable(row.create_sub_fragment):
            raise ValueError("Plugin settings page is no longer available")
        rows = [child for child in row.create_sub_fragment() if child is not None]
    fields = []
    for index, row in enumerate(rows):
        if not isinstance(row, (Custom, Divider, EditText, Header, Input, Selector, Switch, Text)):
            raise ValueError(f"Unsupported setting type: {type(row).__name__}")
        field = {"index": index, "type": type(row).__name__, "title": getattr(row, "text", getattr(row, "hint", "")),
                 "subtext": getattr(row, "subtext", ""), "icon": getattr(row, "icon", ""),
                 "long_click": callable(getattr(row, "on_long_click", None))}
        if isinstance(row, (Input, Switch, Selector, EditText)):
            field["value"] = plugin.get_setting(row.key, row.default)
        if isinstance(row, Selector):
            field["items"] = row.items
        if isinstance(row, EditText):
            field.update(multiline=row.multiline, max_length=row.max_length)
        if isinstance(row, Text):
            field.update(clickable=callable(row.on_click), subpage=callable(row.create_sub_fragment),
                         accent=row.accent, red=row.red)
        if isinstance(row, Custom):
            factory = getattr(row, "_ax_owner", None)
            if factory is None and isinstance(row.factory, SimpleSettingFactory):
                factory = row.factory
            java_factory = getattr(row.factory, "java", row.factory)
            native = java_factory is not None and not isinstance(java_factory, SimpleSettingFactory) and hasattr(java_factory, "isClickable")
            field.update(clickable=callable(row.on_click) or bool(factory and factory.is_clickable) or bool(native and java_factory.isClickable()),
                         long_click=callable(row.on_long_click) or bool(factory and callable(factory.on_long_click)) or bool(native and not factory),
                         subpage=callable(row.create_sub_fragment),
                         direct_view=row.view is not None or (not native and factory is None and callable(row.factory)),
                         native_item=row.item is not None or factory is not None or native)
        fields.append(field)
    plugin._settings_rows = rows
    return json.dumps(fields)


@_plugin_callback
def custom_setting_view(plugin_id, index, context):
    row = _active[plugin_id]._settings_rows[index]
    if not isinstance(row, Custom):
        raise ValueError("Custom setting requires an Android View")
    if row.view is not None:
        return row.view
    if callable(row.factory):
        return row.factory(context, *(row.factory_args or ()))
    raise ValueError("Custom setting requires an Android View")


@_plugin_callback
def custom_setting_item(plugin_id, index, context, list_view, account, class_guid, resources):
    row = _active[plugin_id]._settings_rows[index]
    if not isinstance(row, Custom):
        raise ValueError("Expected a custom setting")
    if row.item is not None:
        return row.item
    factory = row.factory
    java_factory = getattr(factory, "java", factory)
    if java_factory is not None and not isinstance(java_factory, SimpleSettingFactory) and hasattr(java_factory, "create"):
        from com.exteragram.messenger.plugins import Plugin
        from com.exteragram.messenger.plugins.models import CustomSetting
        active = _active[plugin_id]
        owner = Plugin(plugin_id, active.name or plugin_id)
        owner.setEnabled(True)
        owner.setVersion(str(active.version or "1.0"))
        owner.setEngine("elyx-py" if getattr(active, "_ax_engine", None) else "python")
        setting = CustomSetting(java_factory, row.factory_args, None, None, None, row.link_alias)
        item = java_factory.create(owner, setting, row.factory_args)
        if item is None:
            raise ValueError("Setting factory returned no item")
        row._ax_java = (owner, java_factory, setting)
        item.settingItem = setting
        return item
    if not isinstance(factory, SimpleSettingFactory):
        raise ValueError("Expected a SimpleSettingFactory")
    from org.telegram.ui.Components import UItem
    view = factory.create_view(context, list_view, account, class_guid, resources)
    item = UItem.asCustomShadow(view) if factory.is_shadow else UItem.asCustom(view)
    if factory.create_item is not None:
        custom = factory.create_item(_active[plugin_id], row, row.factory_args)
        if custom is not None:
            item = custom
            item.view = view
    factory.bind_view(view, item, False, list_view.adapter, list_view)
    return item


@_plugin_callback
def change_setting(plugin_id, index, value):
    plugin = _active[plugin_id]
    row = plugin._settings_rows[index]
    valid = (isinstance(row, Switch) and type(value) is bool
             or isinstance(row, (Input, EditText)) and isinstance(value, str)
             or isinstance(row, Selector) and type(value) is int and 0 <= value < len(row.items))
    if not valid:
        raise ValueError("Invalid setting value")
    if isinstance(row, EditText):
        if row.max_length > 0 and len(value) > row.max_length:
            raise ValueError("Text is longer than the setting allows")
        if value and row.mask and not re.fullmatch(row.mask, value):
            raise ValueError("Text does not match the setting format")
    plugin.set_setting(row.key, value)
    if callable(row.on_change):
        row.on_change(value)


@_plugin_callback
def click_setting(plugin_id, index, view, long_click=False, item=None):
    plugin = _active[plugin_id]
    row = plugin._settings_rows[index]
    action = "on_long_click" if long_click else "on_click"
    callback = getattr(row, action, None)
    if callable(callback):
        result = callback(view)
        return result if isinstance(result, str) else ""
    if isinstance(row, Custom) and hasattr(row, "_ax_java"):
        owner, java_factory, _ = row._ax_java
        (java_factory.onLongClick if long_click else java_factory.onClick)(owner, item, view)
        return ""
    if isinstance(row, Custom) and isinstance(row.factory, SimpleSettingFactory):
        callback = getattr(row.factory, action)
        if callable(callback):
            result = callback(plugin, item, view)
            return result if isinstance(result, str) else ""
    return ""

def sdk_controller(plugin_id, action, *args):
    """Native SDK bridge. Never start or expose another plugin through settings."""
    plugin = _active.get(plugin_id)
    scope = lifecycle.capture_scope()
    if plugin is None and scope is not None and scope.plugin_id == plugin_id:
        plugin = getattr(scope, "ax_instance", lambda: None)()
    if (plugin is None or plugin._lifecycle.stop_event.is_set() or
            (scope is not None and scope is not plugin._lifecycle)):
        return False if action == "active" else None
    if action == "active":
        return True
    engine = getattr(plugin, "_ax_engine", None)
    if action == "engine":
        return engine.ID if engine else "python"
    if action == "path":
        return plugin._ax_sdk_path
    with lifecycle.plugin_context(plugin_id):
        if action in ("add_event", "remove_event"):
            name, partial, priority = args
            if name == "send_message_hook":
                if action == "add_event":
                    plugin.add_on_send_message_hook(priority)
                else:
                    plugin.remove_on_send_message_hook()
            elif action == "add_event":
                plugin.add_hook(name, partial, priority)
            else:
                plugin.remove_hook(name, True)
                plugin.remove_hook(name, False)
            return
        if action == "rows":
            if getattr(plugin, "_ax_creating_rows", False):
                return []
            plugin._ax_creating_rows = True
            try:
                return [row for row in plugin.create_settings() if row is not None]
            finally:
                plugin._ax_creating_rows = False
        if engine is not None:
            actions = {"all":engine.getAllPluginSettings, "get":engine.getPluginSetting,
                       "set":engine.setPluginSetting, "clear":engine.clearPluginSettings}
            if action in actions:
                return actions[action](plugin_id,*args)
        if action == "all":
            return plugin.export_settings()
        if action == "get":
            return plugin.get_setting(*args)
        if action == "set":
            return plugin.set_setting(*args)
        if action == "clear":
            return plugin.import_settings({}, False)
        raise ValueError("Invalid SDK action")
