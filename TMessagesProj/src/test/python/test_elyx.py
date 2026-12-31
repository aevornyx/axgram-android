import base64
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
import plugin_manager as m


def pack(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
    return m.prepare_plugin_file(base64.b64encode(stream.getvalue()).decode())


def sample(key="example", version="1", extra="", helper="42"):
    return pack({
        "metainfo.json": json.dumps(dict(id=key, name="Sample", version=version)),
        "main.py": """from base_plugin import BasePlugin
from elyx import settings, assets, strings
from helpers import answer
class Sample(BasePlugin):
    def on_plugin_load(self):
        settings['count'] = settings('count', 0) + 1
        self.result = (answer, assets.read_text('name.txt'), strings.test)
        """ + extra,
        "helpers.py":"answer = " + helper,
        "assets/name.txt":"hello",
        "strings.json":'{"test":"ok"}'
    })


class BundleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.root = temp.name
        self.addCleanup(temp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)

    def test_isolation(self):
        for key,v in (("first",1),("second",2)):
            src = sample(key,helper=str(v))
            self.assertEqual(json.loads(m.inspect_local(self.root,src))["compatibility_gaps"],[])
            m.install(self.root,src)
            m.enable(self.root,key)
            self.assertEqual(m._active[key].result,(v,"hello","ok"))
        m.disable("first",self.root)
        self.assertNotIn("ElyxPlugins.first.helpers",sys.modules)
        self.assertIn("ElyxPlugins.second.helpers",sys.modules)
        self.assertNotIn("helpers",sys.modules)
        m.set_engine_enabled(self.root,False)
        m.set_engine_enabled(self.root,True)
        self.assertEqual(m._active["second"].get_setting("count"),2)

    def test_yaml_refmap(self):
        src=pack({"refmap.yml":"main: pkg/run.py\nmetainfo: meta.yaml",
                  "meta.yaml":"id: hello\nname: Greeting",
                  "pkg/run.py":"from .helper import Plugin",
                  "pkg/helper.py":"from base_plugin import BasePlugin\nclass Plugin(BasePlugin): pass"})
        m.install(self.root,src)
        m.enable(self.root,"hello")
        self.assertEqual(m._active["hello"].id,"hello")

    def test_no_execution_in_preview(self):
        src=sample(helper="__import__('os').getcwd()\nraise Exception()")
        data=json.loads(m.inspect_local(self.root,src))
        self.assertIn('dynamic',data['analysis']['findings'])
        m.install(self.root,src)
        self.assertIn("raise Exception()",json.loads(m.installed_read_source(self.root,"example"))["source"])
        self.assertNotIn("example",m._active)

    def test_bad_archive(self):
        for path in ["../other.py","/outside","bad.dll.so","hidden.whl" ,"a/../b","foo.pyc"]:
            with self.assertRaises(ValueError):
                pack({"main.py":"pass","metainfo.json":'{"id":"test","name":"Test"}',path:"x"})

    def test_failed_upgrade(self):
        m.install(self.root,sample())
        m.enable(self.root,"example")
        src=sample(version="2",extra="raise ValueError('bad update')")
        digest=json.loads(m.inspect_local(self.root,src))["installed_hash"]
        m.update_local(self.root,src,digest)
        with self.assertRaisesRegex(ValueError,"bad update"):
            m.enable(self.root,"example")
        self.assertNotIn("ElyxPlugins.example.helpers",sys.modules)
        m.enable(self.root,"example")
        self.assertEqual(m._active["example"].version,"1")
        self.assertEqual(m._active["example"].get_setting("count"),2)

    def test_successful_upgrade(self):
        m.install(self.root,sample())
        src=sample(version="2")
        digest=json.loads(m.inspect_local(self.root,src))["installed_hash"]
        with self.assertRaises(ValueError):
            m.update_local(self.root,src,"stale")
        m.update_local(self.root,src,digest)
        m.enable(self.root,"example")
        self.assertEqual(m._active["example"].version,"2")
        self.assertFalse((Path(self.root)/"example.rollback").exists())
        m.remove(self.root,"example")

    def test_legacy(self):
        s="__id__='test'\n__name__='X'\n"
        self.assertEqual(m.prepare_plugin_file(base64.b64encode(s.encode()).decode()),s)


    def wheel(self, requirement="demo-pkg>=1,<2", corrupt=False):
        import hashlib
        dist="demo_pkg-1.0.dist-info/"
        files={dist+"METADATA":b"Name: demo-pkg\nVersion: 1.0\n",
               dist+"WHEEL":b"Root-Is-Purelib: true\n",
               "demo_pkg/__init__.py":b"answer = 123"}
        record=dist+"RECORD"
        rows=[]
        for path,raw in files.items():
            digest=base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
            rows.append(f"{path},sha256={digest},{len(raw)}")
        files[record]="\n".join(rows+[record+",,"])
        if corrupt:
            files["demo_pkg/__init__.py"]=b"answer = 321"
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as whl:
            for path,data in files.items():
                whl.writestr(path,data)
        return pack({"metainfo.json":json.dumps(dict(id="demo",name="Demo",requirements=requirement)),
                     "refmap.json":'{"wheels":"lib"}',
                     "lib/demo_pkg-1.0-py3-none-any.whl":buffer.getvalue(),
                     "main.py":"from base_plugin import BasePlugin\nfrom demo_pkg import answer\nclass Demo(BasePlugin): result = answer"})

    def test_wheel(self):
        src=self.wheel()
        self.assertEqual(json.loads(m.inspect_local(self.root,src))["compatibility_gaps"],[])
        m.install(self.root,src)
        m.enable(self.root,"demo")
        self.assertEqual(m._active["demo"].result,123)
        self.assertNotIn("demo_pkg",sys.modules)
        m.disable("demo",self.root)
        self.assertNotIn("ax_plugin_demo",sys.modules)
        self.assertNotIn("ElyxPlugins.demo.demo_pkg",sys.modules)

    def test_bad_wheel(self):
        with self.assertRaisesRegex(ValueError,"RECORD"):
            self.wheel(corrupt=True)
        with self.assertRaisesRegex(ValueError,"version mismatch"):
            self.wheel("demo-pkg>=2")

    def test_manual_rollback(self):
        m.install(self.root,sample())
        src=sample(version="3")
        digest=json.loads(m.inspect_local(self.root,src))["installed_hash"]
        m.update_local(self.root,src,digest)
        m.revert_update(self.root,"example")
        m.enable(self.root,"example")
        self.assertEqual(m._active["example"].version,"1")

    def test_cycle_and_cleanup(self):
        src=sample(helper="42\n__name__='changed'\nimport main")
        m.install(self.root,src)
        m.enable(self.root,"example")
        m.disable("example",self.root)
        self.assertFalse(any(k.startswith("ElyxPlugins.example.") for k in sys.modules))
        self.assertNotIn("ax_plugin_example",sys.modules)

    def test_conditions(self):
        from method_hooks import MethodHookParam, HookFilter, hook_filters
        p=MethodHookParam("test",self,["a&&b", -1])
        check=HookFilter.Condition
        self.assertTrue(check("param.thisObject != null && param.args.length == 2 && param.args[0] == 'a&&b'")(p))
        self.assertTrue(check("param.args[1] == -1 && !param.returnEarly")(p))
        self.assertFalse(check("param.args[5] != null")(p))
        self.assertTrue(check("param.thisObject == object || false", self)(p))
        p.setResult(5)
        self.assertTrue(check("param.getResult() >= 4 && param.result < 8")(p))
        for bad in ["param.thisObject.clear()", "object.__class__", "param.args[-1]", "param.getResult(1)", "f()"]:
            with self.assertRaises(ValueError):
                check(bad)
        @hook_filters([HookFilter.RESULT_NOT_NULL, check("param.result == 5")])
        def handler(): pass
        self.assertTrue(all(f(p) for f in handler._hook_filters))

    def test_interrupted_upgrade(self):
        m.install(self.root,sample())
        src=sample(version="2")
        m.update_local(self.root,src,json.loads(m.inspect_local(self.root,src))["installed_hash"])
        state=m._runtime(self.root)
        state["loading"]="example"
        m._save_runtime(self.root,state)
        self.assertTrue(json.loads(m.runtime_status(self.root))["safe_mode"])
        self.assertEqual(json.loads(m.installed_read_source(self.root,"example"))["metadata"]["__version__"],"1")

    def test_reserved_format(self):
        with self.assertRaises(ValueError):
            m.prepare_plugin_file(base64.b64encode(sample().encode()).decode())
        with self.assertRaises(ValueError):
            pack({"metainfo.json":'{"id":"demo","name":"Demo"}',"main.py":"pass","main/sub.py":"pass"})

    def test_requirements(self):
        src="__id__='test'\n__name__='X'\n__requirements__='foo>=1,<2, bar==3'"
        self.assertEqual(m.read_metadata(src)["__requirements__"],["foo>=1,<2","bar==3"])

    def test_environment(self):
        src=pack({"refmap.json":'{"strings":"lang"}',
                  "metainfo.json":'{"id":"langdemo","name":"Locale"}',
                  "lang/strings.json":'{"title":"Test","other":"Default"}',
                  "lang/strings_ru.yml":"title: Привет",
                  "lib/tools.py":"value = 18",
                  "main.py":"""from base_plugin import BasePlugin
from elyxcore import get_environment, import_module
from elyx import strings
class Demo(BasePlugin):
    def on_plugin_load(self):
        self.title = strings.get_with_locale("title", locale="ru-RU")
        self.answer = import_module(".tools","lib").value
        self.env = get_environment()["metainfo"].id
"""})
        m.install(self.root,src)
        m.enable(self.root,"langdemo")
        d=m._active["langdemo"]
        self.assertEqual((d.title,d.answer,d.env),("Привет",18,"langdemo"))
        self.assertEqual(d.strings.get_with_locale("other",locale="ru"),"Default")
        m.disable("langdemo",self.root)
        with self.assertRaises(RuntimeError):
            d.on_plugin_load()

    def test_locales(self):
        from elyxcore.localization import Strings
        s=Strings(all_strings={"en":{"count":["one","few","many"]},"ru":{"hello":"Hi {}"}})
        self.assertEqual(s("hello","Ax",locale="ru_RU"),"Hi Ax")
        self.assertEqual([s.pluralize(i,"count") for i in [1,2,5,11,14,21]],["1 one","2 few","5 many","11 many","14 many","21 one"])

    def test_nested_asset(self):
        from elyxcore.assets import Assets,AssetNotFoundException
        assets=Assets({"refmap":{},"assets":{"assets/data/info.yml":base64.b64encode(b"answer: 42").decode()}})
        self.assertEqual(assets.data.info.content(),{"answer":42})
        self.assertEqual(assets.data.info.filename,"info.yml")
        with self.assertRaises(AssetNotFoundException):
            assets.get("absent")
