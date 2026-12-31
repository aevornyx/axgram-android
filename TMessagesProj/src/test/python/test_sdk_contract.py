import base64
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
from base_plugin import BasePlugin, MethodReplacement, PartialChain
from method_hooks import MethodHookParam
from plugin_bundle import AssetNotFoundException, Assets, Strings
import plugin_manager as manager

class Contract(unittest.TestCase):
    def setUp(self):
        self.plugin = BasePlugin()
        self.plugin._plugin_id = 'contract'
        manager._active['contract'] = self.plugin
        self.addCleanup(manager._active.pop,'contract',None)
        self.owner = SimpleNamespace(getName=lambda:'org.telegram.messenger.DownloadController',
                                     getDeclaredMethods=lambda:[self.method])
        self.method = SimpleNamespace(getDeclaringClass=lambda:self.owner,
            getName=lambda:'hasUnviewedDownloads',getParameterTypes=lambda:[])

    def test_keywords(self):
        class Replace(MethodReplacement):
            def replace_hooked_method(self,p):
                return True
        handle = self.plugin.hook_method(method_or_constructor=self.method,
                xposed_hook=Replace(),priority=None)
        self.assertIn(handle,self.plugin._method_hooks)
        self.plugin.unhook_method(unhook=handle)
        self.assertFalse(self.plugin._method_hooks)
        handles = self.plugin.hook_all_methods(hook_class=self.owner,method_name=self.method.getName(),
                xposed_hook=Replace(),priority=None)
        self.assertEqual(len(handles),1)
        self.plugin.unhook_method(handles)
        self.assertFalse(self.plugin._method_hooks)

    def test_error_on_duplicate(self):
        with self.assertRaises(TypeError):
            self.plugin.hook_method(self.method, method_or_constructor=self.method, before=lambda p:None)

    def test_return_chain(self):
        h = self.plugin.hook_return_value(self.method,lambda c:not c.proceed())
        event = self.plugin._method_hooks[h][0]
        state,*_ = manager.begin_method_hook(event,None,[])
        self.assertEqual(manager.finish_method_hook(state,[],False),[True,True])
        self.plugin.unhook_partial(h)
        self.assertIsNone(manager.begin_method_hook(event,None,[]))
        with self.assertRaises(NotImplementedError):
            self.plugin.hook_return_value(self.method,lambda c:True,occurrence=0)

    def test_return_args(self):
        p = MethodHookParam(self.method,self.owner,[])
        p.setResult(12)
        c = PartialChain(p)
        self.assertEqual(c.arg(0),12)
        self.assertEqual(c.proceed(7),7)
        self.assertIs(c.caller,self.owner)
        with self.assertRaises(TypeError):
            c.proceed(3,4)

    def test_resource_cache(self):
        assets = Assets({'assets':{'assets/img/icon.png':'YWJj'},'refmap':{}})
        with tempfile.TemporaryDirectory() as d,patch('file_utils.get_cache_dir',return_value=d):
            icon = assets.img.icon
            self.assertIs(assets.img.parent, assets)
            self.assertEqual(icon.path.read_bytes(),b'abc')
            self.assertEqual(icon.path, Path(assets['img/icon.png'].path_str))
            icon.path.write_bytes(b'bad')
            self.assertEqual(icon.path.read_bytes(),b'abc')
            self.assertTrue(icon.path.is_relative_to(Path(d)))
            for path in ('../img','img/../icon','img/icon.png/child','/img'):
                with self.assertRaises(AssetNotFoundException):
                    assets.get(path)

    def test_locale_files(self):
        a = Assets({'assets':{'lang/'+k+'.json':base64.b64encode(('{"a":"'+k+'"}').encode()).decode()
                             for k in ['ru','strings_pt_BR','strings_en']},'refmap':{'strings':'lang'}})
        strings = a.strings()
        self.assertEqual(strings("a",locale="pt-BR"),"strings_pt_BR")
        self.assertEqual(strings("a",locale="ru_RU"),"ru")
        self.assertEqual(strings("a",locale="it"),"strings_en")


    def test_scope_and_cleanup(self):
        from extera_utils import lifecycle
        lifecycle.begin("contract")
        self.addCleanup(lifecycle.stop,"contract")
        self.plugin._hook_state_changed = manager._publish_hook_state
        calls=[]
        h=self.plugin.hook_method(self.method,after=lambda p:calls.append(lifecycle.capture_scope().plugin_id))
        event=self.plugin._method_hooks[h][0]
        state,*_=manager.begin_method_hook(event,None,[])
        manager.finish_method_hook(state,[],False)
        self.assertEqual(calls,["contract"])
        self.assertIsNone(lifecycle.capture_scope())

    def test_optional_xposed_imports(self):
        from plugin_compatibility import compatibility_gaps
        src='__id__="probe"\n__name__="Probe"\nfrom de.robv.android.xposed import XC_MethodHook, XposedBridge'
        self.assertIn("Xposed / XC_MethodHook",compatibility_gaps(src))
        with patch("ax_native_ui.available",return_value=True):
            self.assertEqual(compatibility_gaps(src),[])
            self.assertIn("de.robv.android.xposed.XposedHelpers",compatibility_gaps(src+", XposedHelpers"))

