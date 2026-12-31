import json
import tempfile
import unittest
from unittest.mock import patch
import ax_native_ui
import plugin_manager as manager
from plugin_compatibility import embedded_xposed
from test_channel_pages import fixture

PLUGIN = """__id__ = "preview"
__name__ = "Test"
from base_plugin import BasePlugin
# InMemoryDexClassLoader marker without executable DEX
class Preview(BasePlugin):
    def on_plugin_load(self):
        pass
"""

class TestPreview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(manager._unload_all)
        self.root = temp.name
        manager.set_engine_enabled(self.root,True)
        manager.set_unknown_sources(self.root,True)
        manager.install(self.root, PLUGIN)

    @patch.object(ax_native_ui, "bridge", object())
    def test_art_support(self):
        self.assertFalse(embedded_xposed(fixture()))
        self.assertTrue(json.loads(manager.runtime_status(self.root))["art_preview"])

    @patch.object(ax_native_ui, "bridge", object())
    def test_no_start_from_old_preferences(self):
        manager._set_plugin_enabled(self.root,"preview",True)
        manager._restore_enabled(self.root)
        self.assertNotIn("preview",manager._active)
        self.assertNotIn("preview",manager._runtime(self.root)["enabled_plugins"])

    @patch.object(ax_native_ui, "bridge", object())
    def test_explicit_session_only(self):
        manager.enable(self.root,"preview")
        self.assertIn("preview",manager._active)
        manager._unload_all()
        manager._restore_enabled(self.root)
        self.assertNotIn("preview",manager._active)

    @patch.object(ax_native_ui, "bridge", object())
    def test_no_implicit_dex_dependency(self):
        manager.install(self.root, PLUGIN.replace('"preview"', '"other"').replace(
            '# InMemoryDexClassLoader marker without executable DEX','__dependencies__ = ["preview"]'))
        with self.assertRaisesRegex(ValueError, "Enable DEX dependency"):
            manager.enable(self.root,"other")
        self.assertNotIn("preview",manager._active)

