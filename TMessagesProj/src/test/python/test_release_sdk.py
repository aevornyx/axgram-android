import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from importlib import import_module

import plugin_manager as manager
from base_plugin import BasePlugin, BaseHook, UI_METHODS
from method_hooks import MethodHookParam
from extera_utils import lifecycle
from markdown_utils import parse_markdown
import log_utils


class ReleaseSdk(unittest.TestCase):
    def setUp(self):
        lifecycle.begin("release_test")
        self.addCleanup(lifecycle.stop, "release_test")

    def test_registered_method(self):
        plugin = BasePlugin()
        owner, name, args = next(key for key in UI_METHODS if key[1] != "<init>")
        def clazz(value):
            return NS(getName=lambda: value)
        method = NS(getDeclaringClass=lambda: clazz(owner), getName=lambda: name,
                    getParameterTypes=lambda: list(map(clazz, args)))
        calls = []
        hook = BaseHook(plugin, before=calls.append, before_filters=[lambda p: False])
        handle = plugin.hook_method(method, hook, after_filters=None)
        self.assertIs(handle.getHookedMethod(), method)
        _, _, _, before, _, filters, _ = plugin._method_hooks[handle]
        param = MethodHookParam(method, None, ())
        manager._run_method_callback(plugin, param, method, before, filters)
        self.assertFalse(calls)
        hook.before_filters = None
        manager._run_method_callback(plugin, param, method, before, filters)
        self.assertEqual(calls, [param])
        handle.unhook()
        handle.unhook()
        self.assertFalse(plugin._method_hooks)

    def test_logger(self):
        records = []
        logger = log_utils._plugin_logger("release_test")
        logger.add_handler(records.append)
        logger.child("ui").info("loaded %s", "panel")
        log_utils._reset_plugin_logger("release_test")
        logger.info("after unload")
        self.assertEqual([r.message for r in records], ["loaded panel"])

    def test_dump(self):
        data = {"token": "hidden", "password": "hidden"}
        data["cycle"] = data
        text = log_utils.dump(data, 500)
        self.assertNotIn("hidden", text)
        self.assertLess(len(text), 4097)

    def test_nested_text(self):
        parsed = parse_markdown(" **A_😀_** __b__ ~~x~~ ")
        self.assertEqual(parsed.text, " A😀 b x ")
        self.assertEqual([(e.kind, e.offset, e.length) for e in parsed.entities],
                         [("Bold",1,3),("Italic",2,2),("Underline",5,1),("Strike",7,1)])

    def test_pre(self):
        parsed = parse_markdown("```python\nx = 2\n```")
        self.assertEqual(parsed.entities[0].language, "python")
        self.assertEqual(parsed.entities[0].kind, "Pre")

    def test_callbacks(self):
        from elyxcore import gen, gen2
        events = []
        with patch.dict(sys.modules, {"java": NS(dynamic_proxy=lambda interface: object)}):
            with lifecycle.plugin_context("release_test"):
                one = gen(type("Action", (), {}), "run", True, -1)(lambda x,y:x+y, 2)
                two = gen2(type("Actions", (), {}), clicked=events.append, released=events.append)()
            self.assertEqual(one.run(4), 6)
            two.clicked(1)
            two.released(2)
            lifecycle.stop("release_test")
            two.clicked(3)
            self.assertEqual(events, [1,2])
            self.assertEqual(one.run(4), -1)

    def test_dialog(self):
        dialog = Mock()
        dialog.Builder.return_value.create.return_value = dialog
        modules = {"java":NS(dynamic_proxy=lambda c:object,jarray=lambda c:list,jint=int),
                   "java.lang":NS(CharSequence=str), "android.content":NS(DialogInterface=Mock()),
                   "android.os":NS(Looper=NS(getMainLooper=lambda:1,myLooper=lambda:1)),
                   "android_utils":NS(run_on_ui_thread=lambda fn:fn()),
                   "org.telegram.ui.ActionBar":NS(AlertDialog=dialog)}
        calls = []
        with patch.dict(sys.modules, modules):
            sys.modules.pop("ui.alert", None)
            with lifecycle.plugin_context("release_test"):
                builder = import_module("ui.alert").AlertDialogBuilder(None)
                builder.set_on_cancel_listener(calls.append).set_blurred_background(True).create()
            dialog.setBlurParams.assert_called_once_with(0.8,True,True)
            listener = dialog.Builder.return_value.setOnCancelListener.call_args.args[0]
            listener.onCancel(dialog)
            lifecycle.stop("release_test")
            listener.onCancel(dialog)
            self.assertEqual(calls, [builder])

    def test_bulletin(self):
        factory = Mock()
        with patch.dict(sys.modules, {"org.telegram.messenger":NS(R=Mock()),
                "org.telegram.ui":NS(LaunchActivity=Mock()),
                "org.telegram.ui.Components":NS(BulletinFactory=factory),
                "android_utils":NS(R=lambda fn:fn,run_on_ui_thread=lambda fn:fn())}):
            sys.modules.pop("ui.bulletin", None)
            helper = import_module("ui.bulletin").BulletinHelper
            helper.show_file_saved_to_gallery(True, 2, Mock())
            factory.of.return_value.createDownloadBulletin.assert_called_once_with(factory.FileType.VIDEOS,2,None)

    def test_grouped_conditions(self):
        message = NS(isPhoto=lambda: True)
        def visible(text):
            return manager._menu_visible(NS(condition=text), message, None, NS(bot=False))
        self.assertTrue(visible("!user.bot && (message.isPhoto() || message.isVoice())"))
        self.assertFalse(visible("!(message.isPhoto() && chat == null)"))
        self.assertFalse(visible("!unknown()"))
        self.assertFalse(visible("true || unknown()"))
        self.assertFalse(visible("user.bot || (message.isPhoto()"))
        self.assertTrue(visible("user.bot == false && message!=null"))

    def test_method_lookup(self):
        import hook_utils
        owner, name, args = next(key for key in UI_METHODS if key[1] != "<init>")
        def clazz(value):
            return NS(getName=lambda: value, getDeclaredMethods=lambda: [method])
        types = [clazz(t) for t in args]
        method = NS(getName=lambda:name, getParameterTypes=lambda:types)
        self.assertIs(hook_utils.get_method(clazz(owner), name, *types), method)
        self.assertIsNone(hook_utils.get_method(clazz(owner), "notRegistered", *types))

    def test_scoped_navigation(self):
        from base_plugin import IntentHookType
        from intents import IntentsManager
        from test_public_links import Intent
        plugin = BasePlugin()
        plugin._plugin_id = "navigation_sdk"
        manager._active[plugin._plugin_id] = plugin
        self.addCleanup(manager.disable, plugin._plugin_id)
        calls = []
        info = IntentsManager.HandlerInfo(lambda tab: calls.append(tab), host="axgram", path="page/{tab}")
        handle = plugin.add_intent_hook(info, IntentHookType.AFTER)
        with patch.dict(sys.modules, {"android.content":NS(Intent=Intent)}):
            for url in ("tg://login/page/a", "tg://axgram/page/a?key=1", "tg://axgram/page/b"):
                intent = Intent(url)
                result = manager.begin_method_hook("publicTgIntent", None, [intent])
                manager.finish_method_hook(result[0], [intent], False)
        self.assertEqual(calls, ["b"])
        plugin.remove_intent_hook(handle.handler_id)
        self.assertFalse(plugin._method_hooks)

    def test_telegram13_moved_class(self):
        new = NS(CodeHighlighting=object())
        old = NS(MessageObject=object())
        with patch.dict(sys.modules, {"org.telegram.utils.code.highlight": new,
                                      "org.telegram.messenger": old}):
            imported = manager._plugin_import("org.telegram.messenger",
                                              fromlist=("MessageObject", "CodeHighlighting"))
            self.assertIs(imported.CodeHighlighting, new.CodeHighlighting)
            self.assertIs(imported.MessageObject, old.MessageObject)
            self.assertFalse(hasattr(old, "CodeHighlighting"))

    def test_attachment_registration(self):
        from file_utils import FilesController as F
        calls = []
        with lifecycle.plugin_context("release_test"):
            plugin = BasePlugin()
            info = F.FileInfo(".Demo", calls.append, whitelist_places=[F.Place.ChatActivity])
            secret = plugin.add_file_hook(info)
            with self.assertRaises(F.ExtensionAlreadyRegistered):
                plugin.add_file_hook(info)
            with self.assertRaises(F.SecretInvalid):
                plugin.remove_file_hook("demo", "wrong")
            callback = next(iter(plugin._method_hooks.values()))[3]
            message = NS(getDocumentName=lambda:"sample.DEMO",currentAccount=1,messageOwner=object())
            loader, launch = Mock(), Mock()
            launch.getSafeLastFragment.return_value.getClass.return_value.getSimpleName.return_value = "ChatActivity"
            with patch.dict(sys.modules, {"org.telegram.messenger":NS(FileLoader=loader),
                                          "org.telegram.ui":NS(LaunchActivity=launch)}):
                callback(MethodHookParam(None,None,[message,None,None,True]))
                self.assertFalse(calls)
                param = MethodHookParam(None,None,[message,None,None,False])
                callback(param)
                self.assertTrue(param.getResult())
                self.assertEqual(calls[0].file_name, "sample.DEMO")
            plugin.remove_file_hook("DEMO", secret)
            plugin.add_file_hook(info)
        lifecycle.stop("release_test")
        self.assertNotIn("demo", F._registry)
        self.assertFalse(plugin._method_hooks)

    def test_delete_is_confined(self):
        import tempfile
        import file_utils
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            inside = base/"data"
            inside.mkdir()
            (base/"outside").touch()
            (inside/"test").touch()
            with patch.object(file_utils, "get_plugins_dir", return_value=inside), patch.object(
                    file_utils, "get_cache_dir", return_value=inside):
                self.assertFalse(file_utils.delete_file(inside/".."/"outside"))
                self.assertTrue(file_utils.delete_file(inside/"test"))
                self.assertTrue((base/"outside").exists())
