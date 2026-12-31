import tempfile
import unittest
from pathlib import Path
import plugin_manager as manager
from client_utils import account_scope, get_hook_account
from extera_utils.metadata_parser import get_metadata
from extera_utils import lifecycle

SOURCE = """
__id__ = "sample"
__name__ = "Example"
__version__ = "2"
from base_plugin import BasePlugin
from elyxcore.settings import SettingsController
from extera_utils.lifecycle import bind, bind_task, bind_request, capture_scope
class Demo(BasePlugin):
    def on_plugin_load(self):
        self.settings = SettingsController(self.id)
        self.settings["count"] = self.settings("count", 0) + 1
        self.task = bind_task(lambda: self.id, once=True)
        self.reply = bind_request(lambda: self.id)
        self.tap = bind(lambda: self.id)
        self.released = 0
        capture_scope().register_cleanup(self.release)
    def release(self):
        self.released += 1
    def foreign(self):
        return SettingsController("other").get_settings()
    def read(self):
        return self.settings["count"]
"""

class ExteraTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(manager._unload_all)
        self.root = d.name
        manager.set_engine_enabled(self.root, True)
        manager.set_unknown_sources(self.root, True)
        manager.install(self.root, SOURCE)
        manager.enable(self.root, "sample")
        self.obj = manager._active["sample"]

    def test_reload_drops_old_actions(self):
        old = self.obj
        self.assertEqual(old.tap(), "sample")
        manager.set_engine_enabled(self.root, False)
        manager.set_engine_enabled(self.root, True)
        self.assertEqual(old.released, 1)
        self.assertEqual([old.tap(), old.task(), old.reply()], [None]*3)
        new = manager._active["sample"]
        self.assertEqual(new.read(), 2)
        self.assertEqual(new.tap(), "sample")
        with self.assertRaises(PermissionError):
            old.read()

    def test_single_shot_callbacks(self):
        for cb in (self.obj.task, self.obj.reply):
            self.assertEqual(cb(), "sample")
            self.assertIsNone(cb())
        self.assertEqual(self.obj.tap(), self.obj.tap())

    def test_scope_and_identity(self):
        self.assertEqual((self.obj.id,self.obj.name,self.obj.version), ("sample","Example","2"))
        self.assertEqual(self.obj.read(), 1)
        with self.assertRaises(PermissionError):
            self.obj.foreign()
        self.assertIsNone(get_hook_account())
        with account_scope(2):
            with account_scope(1):
                self.assertEqual(get_hook_account(), 1)
            self.assertEqual(get_hook_account(), 2)
        self.assertIsNone(get_hook_account())

    def test_failed_load(self):
        source = SOURCE.replace('"sample"', '"broken"').replace("self.released = 0", "raise RuntimeError('failed')")
        manager.install(self.root, source)
        with self.assertRaisesRegex(RuntimeError, 'failed'):
            manager.enable(self.root, "broken")
        self.assertNotIn("broken", lifecycle._scopes)
        self.assertEqual(self.obj.tap(), "sample")

    def test_metadata(self):
        path = Path(self.root)/"sample.plugin"
        self.assertEqual(get_metadata(str(path))["id"], "sample")


    def test_scoped_client(self):
        from unittest.mock import patch
        from client_utils import get_client
        with account_scope(3), patch("client_utils.send_message") as send:
            self.assertEqual(self.obj.client(), get_client(3))
            self.obj.client(1).send_text(17, "Test", parse_mode="html")
            send.assert_called_once_with({"peer":17, "message":"Test"}, "html", account=1)

    def test_cleanup_api(self):
        from unittest.mock import Mock
        cleanup = Mock()
        self.obj.register_cleanup(cleanup)
        manager.disable("sample", self.root)
        self.assertTrue(self.obj.stop_event.is_set())
        self.assertFalse(self.obj.enabled or self.obj.initialized)
        cleanup.assert_called_once_with()

    def test_file_roundtrip(self):
        import file_utils
        from unittest.mock import patch
        with patch.object(file_utils, "get_plugins_dir", return_value=self.root), patch.object(file_utils, "get_cache_dir", return_value=self.root):
            path = Path(self.root)/"sub"/"x.bin"
            file_utils.write_file_bytes(path, bytes(range(256)))
            self.assertEqual(file_utils.read_file_bytes(path), bytes(range(256)))
            self.assertEqual(file_utils.list_dir(self.root, True, extensions=[".bin"]), [str(path)])

    def test_formatting(self):
        import sys
        import importlib
        from types import ModuleType, SimpleNamespace
        from unittest.mock import patch
        fake = ModuleType("org.telegram.tgnet")
        fake.TLRPC = SimpleNamespace(**{"TL_messageEntity"+key:type(key,(),{}) for key in
            "Code Pre Strike TextUrl Bold Italic Underline Spoiler CustomEmoji Blockquote".split()})
        with patch.dict(sys.modules, {"org.telegram.tgnet":fake}):
            fmt = importlib.import_module("extera_utils.text_formatting")
            result = fmt.parse_text("\U0001f642 <b>test</b>", "html", True)
            self.assertEqual(result["caption"], "\U0001f642 test")
            entity, = result["entities"]
            self.assertEqual((entity.offset,entity.length), (3,4))
            self.assertEqual(fmt.parse_text("**test**", "markdown")["message"], "test")
