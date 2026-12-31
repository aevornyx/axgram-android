from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import tempfile, json, zipfile, sys, io
from elyxcore import _plugin as wheels
from elyxcore._plugin_engine import engine
import plugin_manager as m
from plugin_bundle import prepare_bytes


def make(key,extra,**files):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        z.writestr("metainfo.json",json.dumps(dict(id=key,name="Sample",description="{about}")))
        z.writestr("strings.json",'{"en":{"about":"Local description"}}')
        z.writestr("main.py","from base_plugin import BasePlugin\n"+extra)
        for k,v in files.items():
            z.writestr(k,v)
    return prepare_bytes(b.getvalue())


class SDKLoad(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.root=tmp.name
        self.addCleanup(tmp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)

    def start(self,key,code,**files):
        m.install(self.root,make(key,code,**files))
        m.enable(self.root,key)
        return m._active[key]

    def test_registry(self):
        key="sdk_registry"
        self.start(key,"class Entry(BasePlugin): pass")
        self.assertEqual(m.sdk_controller(key,"engine"), "elyx-py")
        m.sdk_controller(key,"set","n",12)
        self.assertEqual(m.sdk_controller(key,"get","n",0),12)
        self.assertEqual(m.sdk_controller(key,"all"),{"n":12})
        m.sdk_controller(key,"clear")
        self.assertEqual(m.sdk_controller(key,"all"),{})
        m.disable(key,self.root)
        self.assertIsNone(m.sdk_controller(key,"engine"))

    def test_isolated_data(self):
        code="""from bundle import labels, defaults
from . import notes
from elyx import import_module
class Entry(BasePlugin):
    def on_plugin_load(self):
        self.result = (labels.title, labels.nested.flag, labels['get'], 'get' in labels,
                       defaults.option, notes.content, import_module('bundle.labels') is labels)
"""
        for key in ["data_one","data_two"]:
            p=self.start(key,code,**{"bundle/labels.json":json.dumps({"title":key,"nested":{"flag":1},"get":"safe"}),
                  "bundle/defaults.yaml":"option: enabled","notes.txt":"hello"})
            self.assertEqual(p.result,(key,1,"safe",True,"enabled","hello",True))
            self.assertEqual(p.description,"Local description")
        self.assertNotIn("bundle.labels",sys.modules)
        self.assertNotIn("notes",sys.modules)
        m.disable("data_one",self.root)
        self.assertNotIn("data_one",engine.plugins_instances)
        self.assertIn("data_two",engine.plugins_instances)

    def test_failed_load_clean(self):
        for i,code in enumerate(['raise RuntimeError("error")',
            'class Entry(BasePlugin):\n    def on_plugin_load(self): raise RuntimeError("error")']):
            key=f"broken{i}"
            with self.assertRaises(Exception):
                self.start(key,code)
            self.assertNotIn(key,engine.environments)
            self.assertNotIn(key,engine.plugins_instances)
            self.assertFalse(any(k.startswith("ElyxPlugins."+key+".") for k in sys.modules))

    def test_unload_scope(self):
        obj=self.start("closed_sdk", """from extera_utils import lifecycle
class Entry(BasePlugin):
    def on_plugin_unload(self):
        self.cleaned = lifecycle.capture_scope() is self._lifecycle
""")
        m.disable("closed_sdk",self.root)
        self.assertTrue(obj.cleaned)

    def test_imported_base(self):
        obj=self.start("sub_sdk","from support import Parent\nclass Child(Parent): label=1",
                  **{"support.py":"from base_plugin import BasePlugin\nclass Parent(BasePlugin): pass"})
        self.assertEqual(obj.label,1)

    def test_data_precedence(self):
        obj=self.start("prior_sdk","import json, data\nclass Entry(BasePlugin): label=data.flag,json.loads('true')",
                       **{"json.txt":"blocked","data.json":"{}","data.py":"flag=5"})
        self.assertEqual(obj.label,(5,True))


class LocalWheels(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        mock=patch.object(wheels,"PluginsController",SimpleNamespace(getInstance=lambda: SimpleNamespace(pluginsDir=self.root)))
        mock.start()
        self.addCleanup(mock.stop)
        self.plugin=SimpleNamespace(dir_path=tmp.name,structure=SimpleNamespace(wheels_path="wheels"))
        (self.root/"wheels").mkdir()

    def ship(self,path,code):
        with zipfile.ZipFile(self.root/"wheels"/"demo-1-py3-none-any.whl","w") as z:
            z.writestr(path,code)
        wheels._install_local_wheels(self.plugin,"sample")

    def test_failed_replace(self):
        before=list(sys.path)
        self.ship("example.py","VALUE=1")
        old=wheels._read_wheel_roots("sample")
        with self.assertRaises(SyntaxError):
            self.ship("example.py","1 =")
        self.assertEqual(old,wheels._read_wheel_roots("sample"))
        self.assertEqual((old[0]/"example.py").read_text(),"VALUE=1")
        self.assertEqual(before,sys.path)

    def test_outside_root(self):
        with self.assertRaises(wheels.SecurityError):
            self.ship("../bad.py","")
        with self.assertRaises(wheels.SecurityError):
            wheels._clear_local_wheels("..")
        self.assertFalse((self.root/"bad.py").exists())
