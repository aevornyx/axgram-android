from pathlib import Path
import tempfile, io, json, zipfile, base64, hashlib, sys, unittest
import plugin_manager as m
from plugin_bundle import prepare_bytes


def archive(key, version, answer, fail=False):
    dist="sample_dep-1.0.dist-info/"
    files = {dist+"METADATA":b"Name: sample-dep\nVersion: 1.0\n",
             dist+"WHEEL":b"Root-Is-Purelib: true\n",
             "sample_dep/__init__.py":b"from . import state\nanswer=state.value",
             "sample_dep/state.json":json.dumps({"value":answer}).encode()}
    record=dist+"RECORD"
    rows=[]
    for path,raw in files.items():
        digest=base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
        rows.append(f"{path},sha256={digest},{len(raw)}")
    files[record]="\n".join(rows+[record+",,"])
    whl=io.BytesIO()
    with zipfile.ZipFile(whl,"w") as z:
        for path,raw in files.items():
            z.writestr(path,raw)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("refmap.json",'{"wheels":"lib"}')
        z.writestr("metainfo.json",json.dumps(dict(id=key,version=str(version),name="Example",requirements=["sample-dep==1"])))
        z.writestr("lib/sample_dep-1.0-py3-none-any.whl",whl.getvalue())
        z.writestr("main.py","from base_plugin import BasePlugin\nfrom sample_dep import answer\nclass Example(BasePlugin):\n    value=answer\n"+
             ("    def on_plugin_load(self): raise RuntimeError('failed v2')" if fail else ""))
    return prepare_bytes(buf.getvalue())


class WheelLifecycle(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.root=tmp.name
        self.addCleanup(tmp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)

    def test_isolation_replace_and_remove(self):
        original=list(sys.path)
        for key,value in (("wheel_a",1),("wheel_b",2)):
            m.install(self.root,archive(key,1,value))
            m.enable(self.root,key)
            self.assertEqual(m._active[key].value,value)
        m.disable("wheel_a",self.root)
        new=archive("wheel_a",2,3)
        m.update_local(self.root,new,json.loads(m.inspect_local(self.root,new))["installed_hash"])
        m.enable(self.root,"wheel_a")
        self.assertEqual(m._active["wheel_a"].value,3)
        self.assertEqual(m._active["wheel_b"].value,2)
        m.remove(self.root,"wheel_a")
        self.assertFalse(any(k.startswith("ElyxPlugins.wheel_a.") for k in sys.modules))
        self.assertNotIn("sample_dep",sys.modules)
        self.assertEqual(original,sys.path)

    def test_failed_upgrade_restores_wheel(self):
        key="wheel_rollback"
        m.install(self.root,archive(key,1,1))
        new=archive(key,2,2,True)
        m.update_local(self.root,new,json.loads(m.inspect_local(self.root,new))["installed_hash"])
        with self.assertRaisesRegex(RuntimeError,"failed v2"):
            m.enable(self.root,key)
        m.enable(self.root,key)
        self.assertEqual(m._active[key].value,1)
