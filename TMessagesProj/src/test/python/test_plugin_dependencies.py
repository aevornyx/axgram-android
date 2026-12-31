import json
import sys
import tempfile
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import plugin_manager as manager


class DependencyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(manager._unload_all)
        self.root = directory.name
        manager.set_unknown_sources(self.root, True)
        manager.set_engine_enabled(self.root, True)

    def install(self, key, body="", dependencies=()):
        source = f"""
from base_plugin import BasePlugin
__id__ = {key!r}
__name__ = {key!r}
__dependencies__ = {list(dependencies)!r}
{body}
class Plugin(BasePlugin):
    pass
"""
        manager.install(self.root, source)

    def test_transitive_preview_for_arbitrary_providers(self):
        self.install("test_base", "def callback(): pass")
        self.install("test_middle", "from test_base import missing", ["test_base"])
        self.install("test_top", "import test_middle", ["test_middle"])
        self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_top")),
                         ["test_base.missing"])
        self.assertFalse(manager._active)

    def test_preview_cycle(self):
        self.install("test_a", dependencies=["test_b"])
        self.install("test_b", dependencies=["test_a"])
        self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_a")),
                         ["Cyclic plugin dependency: test_a"])

    def test_selector_subtext(self):
        self.install("test_selector", """
from ui.settings import Selector
def rows(self):
    return [Selector('mode', 'Mode', 1, ['A', 'B'], 'icon', subtext='Choose mode')]
""")
        manager.enable(self.root, "test_selector")
        plugin = manager._active["test_selector"]
        plugin.create_settings = lambda: plugin._plugin_module.rows(plugin)
        row, = json.loads(manager.settings("test_selector"))
        self.assertEqual((row["subtext"], row["icon"], row["value"]), ("Choose mode", "icon", 1))

    def test_quanta_preview_checks_requested_symbols_without_running(self):
        self.install("quantahut", """
raise AssertionError("preview executed provider")
sys.modules['ui.quanta'].MultiSelector = object()
""")
        self.install("test_ui", """
from ui.quanta import MultiSelector as Selector, BottomSheet
from quantahut import export_plugin_settings
""", ["quantahut"])
        self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_ui")),
                         ["quantahut.export_plugin_settings", "ui.quanta.BottomSheet"])
        self.assertNotIn("ui.quanta", sys.modules)

    def test_quanta_version_guard(self):
        self.install("test_ui", """
import quantahut
from packaging.version import Version
if hasattr(quantahut, '__version__') and Version(str(quantahut.__version__)) < Version("1.5.2"):
    raise Exception("outdated")
""", ["quantahut"])
        for version, expected in (("1.5.1", ["quantahut>=1.5.2 (1.5.1)"]),
                                  ("1.5.2", []), ("1.5.3.6-Beta", [])):
            self.install("quantahut", f"__version__ = {version!r}")
            self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_ui")), expected)
            manager._plugin_path(self.root, "quantahut").unlink()

    def test_quanta_provider_restart_and_removal(self):
        self.install("quantahut", """
import sys, types
sys.modules['ui.quanta'] = types.ModuleType('ui.quanta')
sys.modules['ui.quanta'].MultiSelector = object()
sys.modules['ui.quanta'].BottomSheet = object()
""")
        self.install("test_ui", "from ui.quanta import MultiSelector, BottomSheet", ["quantahut"])
        self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_ui")), [])
        self.assertNotIn("ui.quanta", sys.modules)
        manager.enable(self.root, "test_ui")
        first = sys.modules["ui.quanta"]
        manager._unload_all()
        self.assertNotIn("ui.quanta", sys.modules)
        manager.enable(self.root, "test_ui")
        self.assertIsNot(first, sys.modules["ui.quanta"])

    def test_quanta_incomplete_provider_and_failed_start(self):
        self.install("quantahut", """
import sys, types
sys.modules['ui.quanta'] = types.ModuleType('ui.quanta')
raise ValueError("provider failed")
""")
        self.install("test_ui", "from ui.quanta import BottomSheet", ["quantahut"])
        self.assertIn("ui.quanta", json.loads(manager.installed_compatibility(self.root, "test_ui")))
        with self.assertRaisesRegex(ValueError, "provider failed"):
            manager.enable(self.root, "test_ui")
        self.assertNotIn("ui.quanta", sys.modules)

    def test_import_order_restart_and_disable(self):
        self.install("test_library", "answer = 42")
        self.install("test_consumer", "from test_library import answer\nassert answer == 42", ["test_library"])
        self.assertEqual(json.loads(manager.installed_compatibility(self.root, "test_consumer")), [])
        manager.enable(self.root, "test_consumer")
        self.assertEqual(list(manager._active), ["test_library", "test_consumer"])
        self.assertEqual(sys.modules["test_library"].answer, 42)
        with self.assertRaisesRegex(ValueError, "test_consumer"):
            manager.disable("test_library", self.root)
        manager.dispatch_app_event(self.root, "STOP")
        self.assertNotIn("test_library", sys.modules)
        manager.dispatch_app_event(self.root, "START")
        self.assertEqual(list(manager._active), ["test_library", "test_consumer"])

    def test_safe_mode_quarantines_transitive_dependents(self):
        self.install("test_library")
        self.install("test_middle", dependencies=["test_library"])
        self.install("test_consumer", dependencies=["test_middle"])
        self.install("test_other")
        manager.enable(self.root, "test_consumer")
        manager.enable(self.root, "test_other")
        manager._unload_all()
        state = manager._runtime(self.root)
        state["loading"] = "test_library"
        manager._save_runtime(self.root, state)
        manager.dispatch_app_event(self.root, "START")
        self.assertFalse(manager._active)
        manager.set_safe_mode(self.root, False)
        self.assertEqual(list(manager._active), ["test_other"])
        self.assertEqual(manager._runtime(self.root)["enabled_plugins"], ["test_other"])

    def test_read_status_during_load_is_not_a_crash(self):
        self.install("test_status", "import plugin_manager as m\nassert not m._runtime(" + repr(self.root) + ")['safe_mode']")
        manager.enable(self.root, "test_status")
        self.assertFalse(manager._runtime(self.root)["safe_mode"])

    def test_missing_and_cyclic_dependencies(self):
        self.install("test_parent", dependencies=["test_child"])
        with self.assertRaisesRegex(ValueError, "Install plugin dependency: test_child"):
            manager.enable(self.root, "test_parent")
        self.install("test_child", dependencies=["test_parent"])
        with self.assertRaisesRegex(ValueError, "test_parent -> test_child -> test_parent"):
            manager.enable(self.root, "test_parent")
        self.assertFalse(manager._active)

    def test_failed_dependent_rolls_back_new_library(self):
        self.install("test_library", "answer = 42")
        self.install("test_broken", "raise RuntimeError('fixture failure')", ["test_library"])
        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            manager.enable(self.root, "test_broken")
        self.assertFalse(manager._active)
        self.assertNotIn("test_library", sys.modules)
        self.assertNotIn("test_broken", sys.modules)

    def test_dependency_cannot_replace_existing_module(self):
        self.install("json")
        self.install("test_consumer", dependencies=["json"])
        with self.assertRaisesRegex(ValueError, "conflicts with Python module: json"):
            manager.enable(self.root, "test_consumer")
        self.assertIs(sys.modules["json"], json)

    def test_plugin_java_import_accepts_reflection_interface(self):
        class ReflectionClass:
            def getName(self):
                return "example.Interface"

        java = ModuleType("java")
        java.dynamic_proxy = lambda *args: args
        java.jclass = lambda name: ("Java type", name)
        packages = {"java": java, "java.lang": SimpleNamespace(Class=ReflectionClass)}
        with patch.dict(sys.modules, packages):
            imports = manager._plugin_import("java", fromlist=("dynamic_proxy", "jclass"))
            self.assertEqual(imports.dynamic_proxy(ReflectionClass(), "unchanged"),
                             (("Java type", "example.Interface"), "unchanged"))
            self.assertEqual(imports.jclass("androidx.media3.common.util.Consumer"),
                             ("Java type", "com.google.android.exoplayer2.util.Consumer"))
            self.assertEqual(imports.jclass("example.Interface"), ("Java type", "example.Interface"))
            self.assertIs(manager._plugin_import("java"), java)

    def test_legacy_plugin_keeps_reflection_class_when_calling_get_class(self):
        class ReflectionClass:
            def getClass(self):
                return "java.lang.Class"

        reflected = ReflectionClass()
        instance = SimpleNamespace(getClass=lambda: reflected)
        source = "result = [reflected.getClass(), instance.getClass()]"
        packages = {"java": ModuleType("java"), "java.lang": SimpleNamespace(Class=ReflectionClass)}
        with patch.dict(sys.modules, packages):
            namespace = {"reflected": reflected, "instance": instance}
            exec(manager._compile_plugin(source, "<fixture>", "ui_tweaks", namespace), namespace)
            self.assertEqual(namespace["result"], [reflected, reflected])
            namespace = {"reflected": reflected, "instance": instance}
            exec(manager._compile_plugin(source, "<fixture>", "test_plugin", namespace), namespace)
            self.assertEqual(namespace["result"], ["java.lang.Class", reflected])

    def test_legacy_message_preview_constructor_finds_signature_with_renderer(self):
        constructor = lambda *args: args
        owner = SimpleNamespace(getName=lambda: "org.telegram.ui.Components.MessagePreviewView",
                                getDeclaredConstructor=constructor)
        params = list(range(9))
        source = "result = owner.getDeclaredConstructor(*args)"
        with patch("hook_utils.find_class", return_value="renderer"):
            namespace = {"owner": owner, "args": params}
            exec(manager._compile_plugin(source, "<fixture>", "ui_tweaks", namespace), namespace)
            self.assertEqual(namespace["result"], (0, 1, "renderer", *params[2:]))

            namespace = {"owner": owner, "args": params}
            exec(manager._compile_plugin(source, "<fixture>", "other_plugin", namespace), namespace)
            self.assertEqual(namespace["result"], tuple(params))

    def test_legacy_profile_lookup_drops_only_old_boolean_parameter(self):
        class Profile:
            def getName(self):
                return "org.telegram.ui.ProfileActivity"

            def getDeclaredMethod(self, *args):
                return args

        arguments = ", ".join(f"types[{i}]" for i in range(5))
        source = f'result = owner.getDeclaredMethod("processOnClickOrPress", {arguments})'
        types = [SimpleNamespace(getName=lambda name=name: name)
                 for name in ("int", "android.view.View", "float", "float", "boolean")]
        namespace = {"owner": Profile(), "types": types}
        exec(manager._compile_plugin(source, "<fixture>", "ui_tweaks", namespace), namespace)
        self.assertEqual(namespace["result"], ("processOnClickOrPress", *types[:-1]))
        namespace = {"owner": Profile(), "types": types}
        exec(manager._compile_plugin(source, "<fixture>", "other_plugin", namespace), namespace)
        self.assertEqual(namespace["result"], ("processOnClickOrPress", *types))

    def test_legacy_forward_lookup_keeps_paid_and_forum_parameters_distinct(self):
        owner = SimpleNamespace(getName=lambda: "org.telegram.ui.ChatActivity",
                                getDeclaredMethod=lambda name, *args: (name, *args))
        types = ("ArrayList", "boolean", "boolean", "boolean", "int", "long")
        source = "result = owner.getDeclaredMethod(name, *types)"
        with patch("hook_utils.find_class", return_value="MessageSuggestionParams"):
            namespace = {"owner": owner, "name": "forwardMessages", "types": types}
            exec(manager._compile_plugin(source, "<fixture>", "ui_tweaks", namespace), namespace)
            self.assertEqual(namespace["result"], (
                "forwardMessages", *types, "long", "MessageSuggestionParams"))
            destination_lookup = (*types, "long")
            self.assertEqual(manager._legacy_method(owner, "forwardMessages", *destination_lookup),
                             ("forwardMessages", "ArrayList", "boolean", "boolean", "int",
                              "long", "long", "long", "MessageSuggestionParams"))

    def test_settings_skip_hidden_rows_and_refresh_on_request(self):
        from base_plugin import BasePlugin
        from ui.settings import Switch, Text

        class Fixture(BasePlugin):
            def create_settings(self):
                return [None, Text("Category", create_sub_fragment=lambda: [
                    None, Switch("nested", "Nested option", False),
                ])]

        plugin = Fixture()
        saved = []
        refreshed = []
        plugin._save_preferences = saved.append
        plugin._refresh_settings = lambda: refreshed.append(True)
        with patch.dict(manager._active, {"test_settings": plugin}):
            self.assertEqual(json.loads(manager.settings("test_settings"))[0]["title"], "Category")
            self.assertEqual(json.loads(manager.settings("test_settings", "[0]"))[0]["title"], "Nested option")
            plugin.set_setting("nested", True)
            self.assertEqual(refreshed, [])
            plugin.set_setting("nested", False, reload_settings=True)
            self.assertEqual(saved, [{"nested": True}, {"nested": False}])
            self.assertEqual(refreshed, [True])
