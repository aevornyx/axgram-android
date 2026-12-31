import unittest
from unittest.mock import Mock, patch
from base_plugin import BasePlugin
import ax_partial
import ax_native_ui


class PartialHooks(unittest.TestCase):
    def setUp(self):
        self.plugin = BasePlugin()
        self.method = Mock()
        self.api = {name:Mock() for name in ("ExteraHook","HookTarget","InstructionMatcher","Interceptor")}
        self.builder = self.api["ExteraHook"].hook.return_value
        self.handle = self.builder.intercept.return_value
        self.supports = patch.object(ax_native_ui,"supports",return_value=True)
        self.supports.start()
        self.addCleanup(self.supports.stop)
        api = patch.object(ax_partial,"_partial_api",return_value=self.api)
        api.start()
        self.addCleanup(api.stop)

    def test_select_and_unhook(self):
        other = Mock()
        other.getParameterTypes.return_value = []
        handle = self.plugin.hook_call_site(self.method,other,lambda c:c.proceed(),occurrence=1)
        self.api["HookTarget"].callSite.assert_called_once_with(self.method,other,1)
        self.plugin.unhook_partial(handle)
        self.plugin.unhook_partial(handle)
        self.handle.unhook.assert_called_once()

    def test_unload(self):
        self.plugin.hook_field_write(self.method,Mock(),lambda c:c.proceed())
        ax_native_ui.close(self.plugin)
        self.handle.unhook.assert_called_once()
        with self.assertRaises(RuntimeError):
            self.plugin.hook_field_read(self.method,Mock(),lambda c:3)

    def test_stopped_during_registration(self):
        def stop(listener):
            ax_native_ui.close(self.plugin)
            return self.handle
        self.builder.intercept.side_effect = stop
        with self.assertRaises(RuntimeError):
            self.plugin.hook_return_value(self.method,lambda c:3,occurrence=0)
        self.handle.unhook.assert_called_once()

    def test_reject_out_of_scope_and_invalid_occurrences(self):
        with self.assertRaises(ValueError):
            self.plugin.hook_string_constant(self.method,"demo",lambda c:"ok",occurrence=-2)
        with patch.object(ax_native_ui,"supports",return_value=False):
            with self.assertRaises(NotImplementedError):
                self.plugin.hook_field_read(self.method,Mock(),lambda c:0)
        self.api["ExteraHook"].hook.assert_not_called()

    def test_chain(self):
        raw = Mock()
        raw.getArgs.return_value=[7]
        chain = ax_partial.PartialChain(raw,[Mock()])
        self.assertEqual(chain.args,[7])
        self.assertIs(chain.caller,raw.getCaller.return_value)
        self.assertIs(chain.this_object,raw.getThisObject.return_value)
        with self.assertRaises(TypeError):
            chain.proceed(1,2)
        chain.proceed()
        raw.proceed.assert_called_once_with()
