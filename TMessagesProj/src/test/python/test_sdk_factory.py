from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch
from base_plugin import BasePlugin
from ui.settings import SimpleSettingFactory, Text
import plugin_manager as m
from extera_utils import lifecycle


class SDKFactoryTest(unittest.TestCase):
    def setUp(self):
        self.plugin = BasePlugin()
        self.plugin._plugin_id = "sdk_factory"
        m._active["sdk_factory"] = self.plugin
        self.addCleanup(m._unload_all)

    def test_metadata_subpage_and_callbacks(self):
        taps = []
        factory = SimpleSettingFactory(Mock(), Mock(), create_item=Mock(), is_clickable=True,
            on_click=lambda plugin, item, view: taps.append(item), on_long_click=lambda *a:taps.append("held"),
            equals=Mock(), content_equals=Mock(), attached_view=Mock())
        row = factory("arg", create_sub_fragment=lambda:[Text("child")],link_alias="sub")
        self.plugin.create_settings = lambda:[row]
        field, = json.loads(m.settings("sdk_factory"))
        self.assertFalse(field["direct_view"])
        self.assertTrue(all(field[k] for k in ("native_item","subpage","clickable","long_click")))
        m.click_setting("sdk_factory",0,None,False,123)
        m.click_setting("sdk_factory",0,None,True,123)
        self.assertEqual(taps,[123,"held"])
        self.assertEqual(json.loads(m.settings("sdk_factory","[0]"))[0]["title"],"child")
        self.assertEqual(row.factory_args, ("arg",))
        self.assertEqual(row.link_alias, "sub")

    def test_scope_release(self):
        scope=lifecycle.PluginScope("factory_scope")
        with patch.object(lifecycle,"capture_scope",return_value=scope):
            factory=SimpleSettingFactory(Mock(),Mock())
        factory._native=Mock()
        native=factory._native
        scope.close()
        self.assertFalse(factory.release())
        native.release.assert_called_once()
        with self.assertRaises(RuntimeError):
            factory()
