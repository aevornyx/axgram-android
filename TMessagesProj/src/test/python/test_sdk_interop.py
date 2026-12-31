import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, Mock
from base_plugin import BasePlugin, MenuItemData, MenuItemType, MethodHook
from elyxcore.assets import Asset, load_data_file, normalize_name
from elyxcore.utils import safe_func, safe_run_on_queue, resize_image
from extera_utils import lifecycle
from extera_utils.classes import _select_method
from plugin_compatibility import compatibility_gaps
import file_utils
import hook_utils


class SdkCompatibility(unittest.TestCase):
    def test_keywords_and_conflicts(self):
        obj = BasePlugin()
        item = MenuItemData(MenuItemType.CHAT_ACTION_MENU, "Demo", lambda: None)
        first = obj.add_menu_item(menu_item_data=item)
        second = obj.add_menu_item(item=item)
        self.assertNotEqual(first, second)
        with self.assertRaises(TypeError):
            obj.add_menu_item(item=item, menu_item_data=item)
        self.assertFalse(hook_utils.set_private_field(obj=None,field_name="x",new_value=None))
        self.assertIsNone(hook_utils.get_static_private_field(clazz=None,field_name="unsupported"))

    def test_logger(self):
        obj=BasePlugin()
        obj.logger=Mock()
        obj.log("ok")
        obj.logger.info.assert_called_once_with("ok")
        obj.logger=None
        self.assertIsNotNone(obj.logger)

    def test_local_files(self):
        with tempfile.TemporaryDirectory() as root, patch.object(file_utils,"get_plugins_dir",return_value=root), patch.object(file_utils,"get_cache_dir",return_value=root):
            path=Path(root)/"folder"/"my-file.json"
            file_utils.ensure_dir_exists(dir_path=path.parent)
            file_utils.write_file(file_path=path,content='{"n":1}')
            self.assertEqual(file_utils.read_file(file_path=path),'{"n":1}')
            asset=Asset.from_path(path)
            self.assertEqual(asset.dir_path,path.parent.resolve())
            self.assertEqual(asset.name,normalize_name("my-file"))
            self.assertEqual(asset.content(),load_data_file(path))
            with self.assertRaises(ValueError):
                file_utils.write_file(file_path=path.parent.parent.parent/"denied",content="bad")

    def test_zip_data(self):
        with zipfile.ZipFile(io.BytesIO(),"w") as archive:
            archive.writestr("a.yml","word: test")
            archive.writestr("b.json",'{"n":2}')
            archive.writestr("large.json",b"x"*65537)
            self.assertEqual(load_data_file("a.yml",archive),{"word":"test"})
            self.assertEqual(load_data_file(archive.getinfo("b.json"),archive),{"n":2})
            with self.assertRaises(ValueError):
                load_data_file("large.json",archive)

    def test_managed_callbacks(self):
        lifecycle.begin("managed_callbacks")
        self.addCleanup(lifecycle.stop,"managed_callbacks")
        with lifecycle.plugin_context("managed_callbacks"):
            f=safe_func(lambda n:n+1)
            self.assertEqual(f(3),4)
            with patch("client_utils.run_on_queue") as run:
                safe_run_on_queue(lambda:123)
                task=run.call_args.args[0]
                self.assertEqual(task(),123)
        lifecycle.stop("managed_callbacks")
        self.assertIsNone(f(1))
        self.assertIsNone(task())

    def test_image(self):
        from PIL import Image
        data=io.BytesIO()
        Image.new("RGBA",(6,7),(9,20,30,0)).save(data,"PNG")
        out=resize_image(data.getvalue(),3,4)
        with Image.open(io.BytesIO(out)) as result:
            self.assertEqual((result.size,result.format,result.getpixel((0,0))[3]),((3,4),"PNG",0))
        for bad in (0,-1,4097,True):
            with self.assertRaises(ValueError):
                resize_image(b"",bad,1)

    def test_overloads(self):
        entries={("call",(k,)):k for k in ("java.lang.String","java.lang.Object","boolean","int")}
        for value,key in [(1,"int"),(True,"boolean"),("abc","java.lang.String"),(object(),"java.lang.Object")]:
            self.assertEqual(_select_method(entries,"call",[value]),key)
        with self.assertRaises(TypeError):
            _select_method(entries,"call",[None])
        entries["call",None]="generic"
        self.assertEqual(_select_method(entries,"call",[None]),"generic")

    def test_parent_hook(self):
        class Derived(MethodHook):
            def after_hooked_method(self,param):
                super().after_hooked_method(param)
                return "ok"
        self.assertEqual(Derived().after_hooked_method(None),"ok")

    def test_preview(self):
        source="""__name__='X'
__id__='preview'
from elyxcore.assets import load_data_file, normalize_name
from elyxcore.utils import hash_map, resize_image, safe_func, safe_run_on_queue
"""
        self.assertEqual(compatibility_gaps(source),[])

class PluginDispatch(unittest.TestCase):
    def setUp(self):
        import plugin_manager as manager
        self.manager = manager
        self.plugin = BasePlugin()
        self.plugin._plugin_id = "target"
        self.plugin._menu = {}
        self.plugin._send_hook_priority = 1
        active = patch.dict(manager._active, {"target": self.plugin}, clear=True)
        active.start()
        self.addCleanup(active.stop)
        for key in ("caller", "target"):
            lifecycle.begin(key)
            with lifecycle.plugin_context(key):
                scope = lifecycle.capture_scope()
                self.addCleanup(lifecycle.discard, scope)
                self.addCleanup(scope.close)

    def test_long_press_and_stale_menu(self):
        import json
        normal = Mock(return_value="normal")
        held = Mock(return_value="held")
        item = MenuItemData(MenuItemType.CHAT_ACTION_MENU, "Demo", normal, "a", None, None, None, 4, held)
        self.plugin._menu["a"] = item
        items = json.loads(self.manager.menu_entries("chat_action_menu"))
        self.assertTrue(items[0]["long_click"])
        args = ("target","a","chat_action_menu", None,None,2,None,None,None)
        self.assertEqual(self.manager.click_context_menu(*args, True), "held")
        held.assert_called_once()
        normal.assert_not_called()
        self.assertEqual(held.call_args.args[0]["account"], 2)
        self.assertEqual(self.manager.click_context_menu(*args), "normal")
        self.manager._active.clear()
        self.assertEqual(self.manager.click_context_menu(*args, True), "")
        self.assertEqual(self.manager.click("target","a"), "")
        held.assert_called_once()
        normal.assert_called_once()

    def test_legacy_order_and_missing_action(self):
        normal = Mock()
        item = MenuItemData(MenuItemType.MAIN_MENU, "Demo", normal, "a", None, None, 5, "true")
        self.assertEqual((item.priority,item.condition), (5,"true"))
        self.plugin._menu["a"] = item
        self.assertEqual(self.manager.click("target","a", True), "")
        normal.assert_not_called()

    def test_nested_callbacks(self):
        seen = []
        def check(*args):
            seen.append(lifecycle.capture_scope().plugin_id)
        self.plugin._menu["a"] = MenuItemData(MenuItemType.MAIN_MENU, "Demo", check, on_long_click=check)
        self.plugin.on_send_message_hook = check
        self.plugin.on_app_event = check
        with lifecycle.plugin_context("caller"):
            self.manager.click("target","a", True)
            self.manager.dispatch_hook("send", "", "", 1, object(), None)
            self.manager._notify_app_event(self.plugin, "START")
            self.assertEqual(lifecycle.capture_scope().plugin_id, "caller")
        self.assertEqual(seen, ["target"] * 3)
