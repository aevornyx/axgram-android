import unittest

from base_plugin import BasePlugin, HookFilter, HookResult, HookStrategy, MethodHook, MethodReplacement, hook_account, hook_filters
import plugin_manager as manager


class HookTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(manager._active.clear)
        self.addCleanup(manager.install_hook_state_listener, None)

    def activate(self, key, plugin):
        plugin._plugin_id = key
        plugin._hook_state_changed = manager._publish_hook_state
        manager._active[key] = plugin
        manager._publish_hook_state()

    def test_alias_priority_and_final_replacement(self):
        calls = []

        class First(BasePlugin):
            def pre_request_hook(self, name, account, value):
                calls.append((name, account, hook_account.get()))
                return HookResult(HookStrategy.MODIFY, request=value + "1")

        class Second(BasePlugin):
            def pre_request_hook(self, name, account, value):
                return HookResult(HookStrategy.MODIFY_FINAL, request=value + "2")

        class Last(BasePlugin):
            def pre_request_hook(self, name, account, value):
                calls.append("unexpected")

        for key, plugin, name, partial, priority in [
            ("last", Last(), "setTyping", False, 0),
            ("second", Second(), "Typing", True, 5),
            ("first", First(), "TL_messages_setTyping", False, 10),
        ]:
            self.activate(key, plugin)
            plugin.add_hook(name, partial, priority)

        result = manager.dispatch_hook("pre", "setTyping", "TL_messages_setTyping", 4, "request", None)
        self.assertEqual(result, [False, "request12"])
        self.assertEqual(calls, [("TL_messages_setTyping", 4, 4)])
        self.assertIsNone(hook_account.get())

    def test_error_chain_preserves_failure_and_priority(self):
        calls = []
        class Patch(BasePlugin):
            def post_request_hook(self, name, account, value, error):
                calls.append((value, error, hook_account.get()))
                if self._plugin_id == "bad":
                    return HookResult(HookStrategy.MODIFY, error=123, response="success")
                return HookResult(HookStrategy.MODIFY_FINAL if self._plugin_id == "last"
                                  else HookStrategy.MODIFY, error=error + self._plugin_id)
        for priority, key in enumerate(("ignored", "last", "first", "bad")):
            plugin = Patch()
            plugin.add_hook("request", priority=priority)
            self.activate(key, plugin)
        self.assertEqual(manager.dispatch_hook("post", "request", "", 4, None, "err"),
                         [False, None, "errfirstlast"])
        self.assertEqual(calls, [(None, "err", 4), (None, "err", 4), (None, "errfirst", 4)])
        self.assertIsNone(hook_account.get())

    def test_send_result_positional_compatibility(self):
        class Patch(BasePlugin):
            def on_send_message_hook(self, account, value):
                return HookResult(HookStrategy.MODIFY, None, None, None, None, *self.fields)
        plugin = Patch()
        self.activate("patch", plugin)
        plugin.add_on_send_message_hook()
        for plugin.fields in (("after",), (None, "after")):
            self.assertEqual(manager.dispatch_hook("send", "", "", 2, "before", None), [False, "after"])

    def test_send_cancellation_and_unregistration(self):
        class Plugin(BasePlugin):
            def on_send_message_hook(self, account, params):
                return HookResult(HookStrategy.CANCEL)

        events = []
        listener = type("Listener", (), {
            "setEnabled": lambda self, enabled: events.append(enabled),
            "setMethodEvents": lambda self, events: None,
            "setMenus": lambda self, menus: None,
        })()
        manager.install_hook_state_listener(listener)
        plugin = Plugin()
        self.activate("cancel", plugin)
        plugin.add_on_send_message_hook()
        self.assertEqual(manager.dispatch_hook("send", "", "", 0, "draft", None), [True, None])
        plugin.remove_on_send_message_hook()
        self.assertIsNone(manager.dispatch_hook("send", "", "", 0, "draft", None))
        manager.disable("cancel")
        self.assertEqual(events, [False, False, True, False, False])

    def test_post_error_and_exceptions_leave_value_available_to_next_plugin(self):
        class Broken(BasePlugin):
            def post_request_hook(self, name, account, response, error):
                raise RuntimeError("test failure")

        class Observer(BasePlugin):
            def post_request_hook(self, name, account, response, error):
                calls.append((response, error))
                return HookResult(HookStrategy.MODIFY, response=42)

        calls = []
        for key, plugin, priority in [("broken", Broken(), 10), ("observer", Observer(), 0)]:
            plugin.add_hook("request", priority=priority)
            self.activate(key, plugin)
        with self.assertLogs(level="WARNING"):
            self.assertIsNone(manager.dispatch_hook("post", "request", "", 3, "response", "error"))
        self.assertEqual(calls, [("response", "error")])

    def test_update_and_container_have_distinct_callbacks(self):
        class Plugin(BasePlugin):
            def on_update_hook(self, name, account, update):
                return HookResult(HookStrategy.CANCEL)

            def on_updates_hook(self, name, account, updates):
                return HookResult(HookStrategy.MODIFY, updates=updates + ["item"])

        plugin = Plugin()
        plugin.add_hook("update", match_substring=True)
        self.activate("updates", plugin)
        self.assertEqual(manager.dispatch_hook("update", "updateNew", "", 1, "one", None), [True, None])
        self.assertEqual(manager.dispatch_hook("updates", "updates", "", 1, [], None), [False, ["item"]])

    def test_ui_hooks_filter_replace_and_unregister(self):
        from types import SimpleNamespace

        def named(name):
            return SimpleNamespace(getName=lambda: name)

        method = SimpleNamespace(
            getName=lambda: "setTitle",
            getDeclaringClass=lambda: named("org.telegram.ui.ActionBar.ActionBar"),
            getParameterTypes=lambda: [named("java.lang.CharSequence")],
        )
        events = []

        class TitleHook(MethodHook):
            @hook_filters(HookFilter.ArgumentNotNull(0))
            def before_hooked_method(self, param):
                param.args[0] += " updated"

            def after_hooked_method(self, param):
                events.append(param.args[0])

        class ReplaceTitle(MethodReplacement):
            def replace_hooked_method(self, param):
                return None

        plugin = BasePlugin()
        self.activate("title", plugin)
        handle = plugin.hook_method(method, TitleHook())
        state, skip, result, title = manager.begin_method_hook("actionBarTitle", object(), ["title"])
        self.assertEqual((skip, result, title), (False, None, "title updated"))
        self.assertEqual(manager.begin_method_hook("actionBarTitle", object(), [None])[1:], [False, None, None])
        manager.finish_method_hook(state, ["title updated"], None)
        self.assertEqual(events, ["title updated"])
        handle2 = plugin.hook_method(method, ReplaceTitle(), priority=10)
        state, skip, result, title = manager.begin_method_hook("actionBarTitle", object(), ["title"])
        self.assertEqual((skip, result, title), (True, None, "title"))
        manager.finish_method_hook(state, [title], result)
        self.assertEqual(events, ["title updated"])
        plugin.unhook_method(handle2)
        plugin.unhook_method(handle)
        self.assertIsNone(manager.begin_method_hook("actionBarTitle", object(), ["title"]))

    def test_method_after_receives_result_and_preserves_call_state(self):
        from types import SimpleNamespace

        named = lambda name: SimpleNamespace(getName=lambda: name)
        method = SimpleNamespace(getName=lambda: "hasUnviewedDownloads",
                                 getDeclaringClass=lambda: named("org.telegram.messenger.DownloadController"),
                                 getParameterTypes=lambda: [])
        plugin = BasePlugin()
        self.activate("downloads", plugin)

        def before(param):
            param.setObjectExtra("key", 42)

        def after(param):
            self.assertEqual(param.getObjectExtra("key"), 42)
            self.assertIs(param.getResult(), False)
            param.setResult(True)

        handle = plugin.hook_method(method, before=before, after=after)
        state, skip, _ = manager.begin_method_hook("hasUnviewedDownloads", object(), [])
        self.assertFalse(skip)
        self.assertEqual(manager.finish_method_hook(state, [], False), [True, True])
        plugin.unhook_method(handle)
        self.assertEqual(manager.finish_method_hook(state, [], False), [False, False])

    def test_hook_all_methods_registers_and_removes_each_wired_overload(self):
        from types import SimpleNamespace

        named = lambda name: SimpleNamespace(getName=lambda: name)
        owner = named("org.telegram.ui.Components.ChatActivityEnterView")
        def method(*parameters):
            return SimpleNamespace(getName=lambda: "updateSendAsButton",
                                   getDeclaringClass=lambda: owner,
                                   getParameterTypes=lambda: [named(arg) for arg in parameters])
        owner.getDeclaredMethods = lambda: [method(), method("boolean"), method("boolean", "boolean"), method("int")]
        plugin = BasePlugin()
        self.activate("send_as", plugin)
        seen = []
        handles = plugin.hook_all_methods(owner, "updateSendAsButton", before=lambda p: seen.append(p.args))
        self.assertEqual(len(handles), 3)
        for event, arguments in [("composerSendAsEmpty", []), ("composerSendAsAnimated", [True]),
                                 ("composerSendAs", [False, True])]:
            self.assertIsNotNone(manager.begin_method_hook(event, object(), arguments))
        self.assertEqual(seen, [[], [True], [False, True]])
        for handle in handles:
            plugin.unhook_method(handle)
        self.assertIsNone(manager.begin_method_hook("composerSendAs", object(), [False, True]))

    def test_constructor_hook_runs_after_initialization_and_can_be_removed(self):
        from types import SimpleNamespace

        owner = "org.telegram.ui.Components.AudioPlayerAlert"
        named = lambda name: SimpleNamespace(getName=lambda: name)
        constructor = SimpleNamespace(
            getName=lambda: owner,
            getDeclaringClass=lambda: named(owner),
            getParameterTypes=lambda: [named("android.content.Context"),
                                       named("org.telegram.ui.ActionBar.Theme$ResourcesProvider")],
        )
        plugin = BasePlugin()
        self.activate("constructor", plugin)
        listener = []
        with self.assertRaisesRegex(NotImplementedError, "after initialization"):
            plugin.hook_method(constructor, before=lambda p: None)
        handle = plugin.hook_method(constructor, after=lambda p: listener.append((p.thisObject, p.args)))
        target = object()
        args = ["context", None]
        state, skipped, result, *_ = manager.begin_method_hook("audioAlertConstructed", target, args)
        self.assertFalse(skipped)
        self.assertIsNone(result)
        self.assertFalse(listener)
        manager.finish_method_hook(state, args, None)
        self.assertEqual(listener, [(target, args)])
        plugin.unhook_method(handle)
        self.assertIsNone(manager.begin_method_hook("audioAlertConstructed", target, args))

    def test_static_text_menu_hook_receives_actual_menu_and_no_receiver(self):
        from types import SimpleNamespace

        named = lambda name: SimpleNamespace(getName=lambda: name)
        method = SimpleNamespace(
            getName=lambda: "fillActionModeMenu",
            getDeclaringClass=lambda: named("org.telegram.ui.ChatActivity"),
            getParameterTypes=lambda: [named(name) for name in (
                "android.view.Menu", "org.telegram.tgnet.TLRPC$EncryptedChat", "boolean", "boolean")],
        )
        plugin = BasePlugin()
        self.activate("formatting", plugin)
        observed = []

        class FormatHook(MethodHook):
            @hook_filters(HookFilter.ArgumentNotNull(0))
            def after_hooked_method(self, param):
                observed.append((param.thisObject, param.args[0]))

        plugin.hook_method(method, FormatHook())
        menu = object()
        arguments = [menu, None, True, True]
        state, skip, _, *_ = manager.begin_method_hook("textActionMenu", None, arguments)
        self.assertFalse(skip)
        manager.finish_method_hook(state, arguments, None)
        self.assertEqual(observed, [(None, menu)])
