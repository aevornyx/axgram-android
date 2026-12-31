from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from base_plugin import BasePlugin
from intents import IntentsManager, loading_plugin
import plugin_manager as manager
from method_hooks import UI_METHODS


class Intent:
    def __init__(self, value):
        self.data = value.data if isinstance(value, Intent) else value

    def getData(self):
        return self.data


class PublicLinks(unittest.TestCase):
    def setUp(self):
        self.plugin = BasePlugin()
        self.plugin._plugin_id = "test_public"
        manager._active["test_public"] = self.plugin
        self.addCleanup(manager._active.pop, "test_public", None)
        modules = patch.dict(sys.modules, {"android.content": SimpleNamespace(Intent=Intent)})
        modules.start()
        self.addCleanup(modules.stop)

    def test_handler_priority_unload_and_copy(self):
        calls = []
        def block(intent):
            calls.append(intent.getData())
            intent.data = None
            return True

        with loading_plugin(self.plugin):
            low = IntentsManager.new_global_before_handler(lambda intent: calls.append("low"))
            high = IntentsManager.new_global_before_handler(block, priority=10)
        link = Intent("tg://ayu/test")
        result = manager.begin_method_hook("publicTgIntent", None, [link])
        self.assertEqual(result[1:], [True, True, link])
        self.assertEqual(calls, ["tg://ayu/test"])
        self.assertEqual(link.getData(), "tg://ayu/test")
        self.assertEqual(manager.finish_method_hook(result[0], [link], True), [False, True])
        high.unhandle()
        high.unhandle()
        self.assertIsNone(manager.begin_method_hook("publicTgIntent", None, [link]))
        self.assertEqual(calls[-1], "low")
        manager.disable("test_public")
        self.assertIsNone(manager.begin_method_hook("publicTgIntent", None, [link]))
        low.unhandle()

    def test_unscoped_or_wrong_scheme(self):
        with self.assertRaises(ValueError):
            IntentsManager.new_global_before_handler(lambda intent: True)
        with loading_plugin(self.plugin), self.assertRaises(ValueError):
            IntentsManager.new_global_before_handler(lambda intent: True, scheme="https")

    def test_browser_block(self):
        seen = []
        def block(param):
            seen.append(param.args[1])
            param.setResult(None)
        self.plugin._method_hooks = {object(): ("publicTgUrl", 0, None, block, None, (), ())}
        link = Intent("tg://settings")
        result = manager.begin_method_hook("publicTgUrl", None, [link])
        self.assertEqual(seen, ["tg://settings"])
        self.assertEqual(result[1:], [True, True, link])

    def test_registered_ui_events(self):
        for (owner, name, args), event in UI_METHODS.items():
            if event in ("publicTgUrl", "publicTgIntent"):
                continue
            with self.subTest(event=event):
                target = object()
                calls = []
                def before(param):
                    self.assertIs(param.thisObject, target)
                    calls.append("before")
                def after(param):
                    self.assertEqual(param.getResult(), "original")
                    calls.append("after")
                handle = object()
                self.plugin._method_hooks = {handle: (event, 0, None, before, after, (), ())}
                values = list(range(len(args)))
                result = manager.begin_method_hook(event, target, values)
                self.assertEqual(result[3:], values)
                self.assertEqual(manager.finish_method_hook(result[0], values, "original"), [False, "original"])
                self.assertEqual(calls, ["before", "after"])
                self.plugin.unhook_method(handle)
                self.assertIsNone(manager.begin_method_hook(event, target, values))

    def test_request_registry_does_not_collide_with_plugin_storage(self):
        from base_plugin import HookResult, HookStrategy
        self.plugin._hooks = ["private"]
        self.plugin.pre_request_hook = lambda *args: HookResult(HookStrategy.CANCEL)
        self.plugin.add_hook("setTyping")
        args = ("pre", "setTyping", "", 0, object(), None)
        self.assertEqual(manager.dispatch_hook(*args), [True, None])
        self.plugin.remove_hook("setTyping")
        self.assertIsNone(manager.dispatch_hook(*args))
        self.assertEqual(self.plugin._hooks, ["private"])

    def test_all_player_constructors(self):
        owner = "org.telegram.ui.Components.FragmentContextView"
        def named(name):
            return SimpleNamespace(getName=lambda: name)
        def constructor(types):
            return SimpleNamespace(getName=lambda: owner, getDeclaringClass=lambda: named(owner),
                                   getParameterTypes=lambda: [named(t) for t in types])
        signatures = [types for cls, method, types in UI_METHODS if cls == owner and method == "<init>"]
        reflected = named(owner)
        reflected.getDeclaredConstructors = lambda: [constructor(args) for args in signatures + [("int",)]]
        handles = self.plugin.hook_all_constructors(reflected, after=lambda p: None)
        self.assertEqual(len(handles), 4)
        for h in handles:
            self.plugin.unhook_method(h)
        self.assertFalse(self.plugin._method_hooks)
