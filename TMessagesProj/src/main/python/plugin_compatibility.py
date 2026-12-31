import ast
import importlib.util
from importlib import metadata

import base_plugin
import ax_native_ui
import client_utils
import file_utils
import hook_utils
from plugin_lab import read_metadata
from ui import settings


# Only inspect known AxGram modules for exported names. Do not import anything
# referenced by the plugin to determine whether it is compatible.
_EXPORTS = {
    "elyxcore.utils": frozenset({"LazyDict", "gen", "gen2", "safe_func", "safe_run_on_queue", "hash_map", "resize_image", "mvel_execute"}),
    "elyxcore.assets": frozenset({"load_data_file","normalize_name","Asset","Assets","AssetNotFoundException","AssetsDirNotFoundException"}),
    "elyxcore.localization": frozenset({"Strings"}),
    "extera_utils.classes": frozenset(['Base', 'java_subclass', 'joverride', 'joverload', 'jmethod', 'jfield', 'jconstructor', 'jpreconstructor', 'jgetmethod', 'jsetmethod', 'jmvelmethod', 'jmveloverride', 'jMVELmethod', 'jMVELoverride', 'jclassbuilder', 'PyObj', 'JHelper', 'JField', 'JMvelMethod', 'ClassInterceptor', 'class_proxy', 'release_plugin', 'collect_peers']),
    "intents": frozenset({"IntentsManager"}),
    "zwylib": frozenset({"JsonCacheFile"}),
    "markdown_utils": frozenset({"parse_markdown", "TLEntityType", "ParsedMessage", "RawEntity", "count_chars_until", "to_utf16_len"}),
    "log_utils": frozenset({"LogLevel", "LogRecord", "Logger", "get_logger", "dump"}),
    "base_plugin": frozenset(vars(base_plugin)),
    "ui.settings": frozenset(vars(settings)),
    "ui.alert": frozenset({"AlertDialogBuilder"}),
    "ui.bulletin": frozenset({"BulletinHelper"}),
    "client_utils": frozenset(client_utils.__all__),
    "file_utils": frozenset(file_utils.__all__),
    "hook_utils": frozenset(hook_utils.__all__),
    "android_utils": frozenset({"R", "OnClickListener", "OnLongClickListener",
                                "run_on_ui_thread", "log", "copy_to_clipboard"}),
}
_KNOWN_SDK_MODULES = frozenset({"ui.quanta", "quantahut"})
_ANDROID_NAMESPACES = frozenset({"java", "android", "androidx", "org", "com", "javax", "kotlin"})
_EXTERA_ADAPTERS = frozenset({
    "com.exteragram.messenger.plugins.utils.MenuContextBuilder",
    "com.exteragram.messenger.plugins.PluginsConstants",
    "com.exteragram.messenger.plugins.Plugin",
    "com.exteragram.messenger.plugins.models.CustomSetting",
    "com.exteragram.messenger.plugins.models.DividerSetting",
    "com.exteragram.messenger.plugins.models.EditTextSetting",
    "com.exteragram.messenger.plugins.models.HeaderSetting",
    "com.exteragram.messenger.plugins.models.InputSetting",
    "com.exteragram.messenger.plugins.models.SelectorSetting",
    "com.exteragram.messenger.plugins.models.SettingItem",
    "com.exteragram.messenger.plugins.models.SwitchSetting",
    "com.exteragram.messenger.plugins.models.TextSetting",

    "com.exteragram.messenger.icons.ExteraResources",
    "com.exteragram.messenger.preferences.components.AltSeekbar",
    "com.exteragram.messenger.ExteraConfig",
    "com.exteragram.messenger.plugins.PluginsController",
    "com.exteragram.messenger.plugins.PythonPluginsEngine",
    "com.exteragram.messenger.plugins.utils.PyObjectUtils",
    "com.exteragram.messenger.plugins.hooks.EventHookRecord",
    "com.exteragram.messenger.plugins.hooks.HookRecord",
    "com.exteragram.messenger.plugins.ui.PluginsActivity",
    "com.exteragram.messenger.plugins.ui.PluginSettingsActivity",
    "com.exteragram.messenger.plugins.ui.components.templates.UniversalFragment",
    "com.exteragram.messenger.plugins.ui.components.templates.UniversalView",
    "com.exteragram.messenger.plugins.ui.components.templates.UniversalFrameLayout",
    "com.exteragram.messenger.plugins.hooks.MenuItemRecord",
    "com.exteragram.messenger.plugins.catalog.PluginCategory",
    "com.exteragram.messenger.utils.ChatUtils",
})


def _version_gap(node, versions):
    # Recognize a literal minimum version guard, never evaluate plugin expressions.
    if not isinstance(node, ast.If) or not any(isinstance(s, ast.Raise) for s in node.body):
        return None
    test = node.test
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        test = test.values[-1]
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Lt)):
        return None
    left, right = test.left, test.comparators[0]
    if not all(isinstance(call, ast.Call) and getattr(call.func, "id", None) == "Version"
               and len(call.args) == 1 for call in (left, right)):
        return None
    attr, minimum = left.args[0], right.args[0]
    if isinstance(attr, ast.Call) and getattr(attr.func, "id", None) == "str" and len(attr.args) == 1:
        attr = attr.args[0]
    if not (isinstance(attr, ast.Attribute) and attr.attr == "__version__"
            and isinstance(attr.value, ast.Name) and isinstance(minimum, ast.Constant)
            and isinstance(minimum.value, str)):
        return None
    key = attr.value.id
    current = versions.get(key)
    if current:
        from packaging.version import Version, InvalidVersion
        try:
            if Version(str(current)) < Version(minimum.value):
                return f"{key}>={minimum.value} ({current})"
        except InvalidVersion:
            return f"{key}.__version__ ({current})"
    return None


def embedded_xposed(source):
    """Recognize a missing superclass in literal DEX payloads without loading them."""
    if "DexClassLoader" not in source:
        return False
    import base64
    import struct
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, (str, bytes)):
            continue
        if not 148 <= len(node.value) <= 2_000_000 or not node.value.lstrip().startswith(
                "ZGV4" if isinstance(node.value, str) else b"ZGV4"):
            continue
        try:
            data = base64.b64decode(node.value)
            if not data.startswith(b"dex\n") or len(data) < 112:
                continue
            def u32(offset):
                return struct.unpack_from("<I", data, offset)[0]

            def descriptor(index):
                if index >= u32(64):
                    return b""
                string_index = u32(u32(68) + 4 * index)
                if string_index >= u32(56):
                    return b""
                pos = u32(u32(60) + 4 * string_index)
                for _ in range(5):
                    pos += 1
                    if data[pos - 1] < 128:
                        return data[pos:pos + 96].split(b"\0", 1)[0]
                return b""

            count, start = u32(96), u32(100)
            if start + count * 32 > len(data):
                continue
            needed = set()
            provided = set()
            for pos in range(start, start + count * 32, 32):
                parent = descriptor(u32(pos + 8))
                if parent.startswith(b"Lde/robv/android/xposed/"):
                    needed.add(parent)
                provided.add(descriptor(u32(pos)))
            if ax_native_ui.available():
                provided.update({b"Lde/robv/android/xposed/XC_MethodHook;",
                                 b"Lde/robv/android/xposed/XC_MethodReplacement;"})
            if needed - provided:
                return True
        except (ValueError, IndexError, struct.error):
            continue
    return False


def compatibility_gaps(source, installed_dependencies=(), *, exports=None, versions=None, declared=None, local=()):
    missing = set()
    declared = declared or read_metadata(source)
    if embedded_xposed(source):
        missing.add("Xposed / XC_MethodHook")
    available_plugins = {*installed_dependencies, declared["__id__"]}
    for dependency in declared.get("__dependencies__", []):
        if dependency in installed_dependencies:
            continue
        missing.add(dependency)
    from plugin_requirements import missing_packages
    missing.update(missing_packages(declared.get("__requirements__", ())))
    checked = set()
    # Do not advertise access to credentials simply because the UI helper exists.
    for node in ast.walk(ast.parse(source)):
        if versions and isinstance(node, ast.If):
            gap = _version_gap(node, versions)
            if gap:
                missing.add(gap)
        if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "get_static_private_field"
                and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                and not str(node.args[1].value).startswith("VIEW_TYPE_")):
            missing.add("hook_utils.get_static_private_field (UI constants only)")
        if isinstance(node, ast.Import):
            imports = [(alias.name, ()) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports = [(node.module, tuple(alias.name for alias in node.names))]
        else:
            continue
        for module, names in imports:
            if module.split(".")[0] in local:
                continue
            if module in available_plugins:
                if exports and module in exports:
                    missing.update(f"{module}.{name}" for name in names
                                   if name != "*" and name not in exports[module])
                continue
            if module in _EXPORTS:
                missing.update(f"{module}.{name}" for name in names if name != "*" and name not in _EXPORTS[module])
            elif module == "com.exteragram" or module.startswith("com.exteragram."):
                # Python's Java bridge accepts package imports as well as named classes.
                # A known parent package must not implicitly allow unknown children.
                for path in ([module] if not names else [f"{module}.{n}" for n in names]):
                    if path not in _EXTERA_ADAPTERS and not any(
                            entry.startswith(path + ".") for entry in _EXTERA_ADAPTERS):
                        missing.add(path)
            elif module == "dalvik.system":
                if not ax_native_ui.available():
                    missing.add("dalvik.system")
            elif module == "de.robv.android.xposed":
                supported = {"XC_MethodHook", "XC_MethodReplacement", "XposedBridge"} if ax_native_ui.available() else set()
                if not supported:
                    missing.add("Xposed / XC_MethodHook")
                else:
                    missing.update(module + "." + n for n in names if n != "*" and n not in supported)
            elif module in _KNOWN_SDK_MODULES:
                missing.add(module)
            else:
                root = module.split(".", 1)[0]
                if root in _ANDROID_NAMESPACES or root in checked:
                    continue
                checked.add(root)
                if not _available_module(root):
                    missing.add(root)
    return sorted(missing)


def _available_module(name):
    # find_spec on a dotted name can execute a parent package.
    if not name.isidentifier():
        return False
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False
