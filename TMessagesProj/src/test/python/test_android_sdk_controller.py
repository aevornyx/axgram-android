from pathlib import Path
import tempfile
import unittest
import plugin_manager as m
from extera_utils import lifecycle


class SDKControllerContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        m.set_engine_enabled(self.root, True)
        self.addCleanup(m.set_engine_enabled, self.root, False)
        m.set_unknown_sources(self.root, True)
        for key in ("first_sdk", "second_sdk"):
            m.install(self.root, f"""from base_plugin import BasePlugin
from ui.settings import Header, Switch
__id__ = "{key}"
__name__ = "Test"
class Check(BasePlugin):
    def on_plugin_load(self):
        from plugin_manager import sdk_controller
        assert sdk_controller(self.id, 'active')
        sdk_controller(self.id,'add_event','TestEvent',True,23)
    def create_settings(self):
        return [Header("SDK"), None, Switch("switch","Test",False)]
""")
            m.enable(self.root, key)

    def test_roundtrip(self):
        call=m.sdk_controller
        key="first_sdk"
        self.assertTrue(Path(call(key,"path")).is_file())
        self.assertEqual([r.type for r in call(key,"rows")],["header","switch"])
        call(key,"set","switch",True)
        m.set_engine_enabled(self.root, False)
        self.assertFalse(call(key,"active"))
        self.assertIsNone(call(key,"rows"))
        m.set_engine_enabled(self.root, True)
        self.assertTrue(call(key,"get","switch",False))
        call(key,"clear")
        self.assertEqual(call(key,"all"),{})

    def test_foreign_scope(self):
        with lifecycle.plugin_context("first_sdk"):
            self.assertTrue(m.sdk_controller("first_sdk","active"))
            self.assertFalse(m.sdk_controller("second_sdk","active"))
            m.sdk_controller("second_sdk","set","switch",True)
        self.assertFalse(m.sdk_controller("second_sdk","get","switch",False))

    def test_stopped_plugin(self):
        m.disable("second_sdk",self.root)
        self.assertFalse(m.sdk_controller("second_sdk","active"))
        self.assertIsNone(m.sdk_controller("second_sdk","path"))

    def test_native_events(self):
        k="first_sdk"
        p=m._active[k]
        self.assertEqual(p._ax_request_hooks[("TestEvent",True)],23)
        m.sdk_controller(k,"remove_event","TestEvent",False,0)
        self.assertFalse(p._ax_request_hooks)
        m.sdk_controller(k,"add_event","send_message_hook",False,9)
        self.assertEqual(p._send_hook_priority,9)
        m.sdk_controller(k,"remove_event","send_message_hook",False,0)
        self.assertIsNone(p._send_hook_priority)
