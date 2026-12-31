import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from test_elyx import pack, sample
from plugin_requirements import split_requirements, external_requirements
import plugin_manager as m


def package(key, version):
    prefix = f"ax_fixture-{version}.dist-info/"
    files = {prefix+"METADATA": f"Name: ax-fixture\nVersion: {version}\n".encode(),
             prefix+"WHEEL": b"Root-Is-Purelib: true\n",
             "ax_fixture/__init__.py": b"from .value import answer",
             "ax_fixture/value.py": f"answer = {int(version)}".encode()}
    rows = []
    for path, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        rows.append(f"{path},sha256={digest},{len(data)}")
    files[prefix+"RECORD"] = "\n".join(rows+[prefix+"RECORD,,"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w") as archive:
        for path, data in files.items():
            archive.writestr(path,data)
    return pack({"metainfo.json":json.dumps(dict(id=key,name="Fixture",requirements="ax-fixture=="+version)),
                 "refmap.json":'{"wheels":"lib"}',
                 f"lib/ax_fixture-{version}-py3-none-any.whl":buf.getvalue(),
                 "main.py":"""from base_plugin import BasePlugin
import ax_fixture
import importlib.metadata
from importlib.metadata import version
from importlib import import_module
class Probe(BasePlugin):
    def read(self):
        return (ax_fixture.answer,import_module('ax_fixture.value').answer,
                version('Ax_Fixture'),importlib.metadata.version('ax-fixture'))
"""})

class Dependencies(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.root = temp.name
        self.addCleanup(temp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)

    def test_local_distribution_api(self):
        for key,v in [("alpha","1"),("beta","2")]:
            m.install(self.root, package(key,v))
            m.enable(self.root,key)
            env=m._active[key]._plugin_module._ax_environment
            meta=env.dynamic_import("importlib.metadata")
            self.assertEqual(meta.distribution("Ax_Fixture").version,v)
            self.assertEqual(meta.metadata("ax-fixture")["Name"],"ax-fixture")
            self.assertFalse(meta.requires("ax-fixture"))
            self.assertEqual(meta.version("packaging"),__import__("packaging").__version__)

    def test_local_discovery_without_execution(self):
        src=pack({"metainfo.json":json.dumps(dict(id="discover",name="Test")),
                  "main.py":"from base_plugin import BasePlugin\nfrom importlib.util import find_spec\nclass Test(BasePlugin): pass",
                  "testlib/__init__.py":"raise AssertionError()",
                  "testlib/sub.py":"raise AssertionError()"})
        m.install(self.root,src)
        m.enable(self.root,"discover")
        env=m._active["discover"]._plugin_module._ax_environment
        find=env.modules["main"].find_spec
        self.assertEqual(find(".sub","testlib").origin,"testlib/sub.py")
        self.assertIsNone(find("testlib.missing"))
        self.assertNotIn("testlib",env.modules)
        self.assertIsNotNone(env.modules["main"].__spec__)
        self.assertIsNotNone(find("json"))
        m.disable("discover",self.root)
        with self.assertRaises(ImportError):
            find("testlib")

    def test_isolated_wheel_versions(self):
        for key,v in [('left',1),('right',2)]:
            m.install(self.root,package(key,str(v)))
            m.enable(self.root,key)
        first,second=m._active['left'],m._active['right']
        self.assertEqual(first.read(),(1,1,'1','1'))
        self.assertEqual(second.read(),(2,2,'2','2'))
        m.disable('left',self.root)
        with self.assertRaises(ImportError):
            first.read()
        self.assertEqual(second.read(),(2,2,'2','2'))
        self.assertNotIn("ax_fixture",sys.modules)
        m.enable(self.root,'left')
        self.assertEqual(m._active['left'].read(),(1,1,'1','1'))

    def test_version_map(self):
        src=pack({"metainfo.json":json.dumps(dict(id='consumer',name='Demo',requires={'provider':'>=1,<2'})),
                  "main.py":"raise AssertionError()"})
        m.install(self.root,sample('provider','2'))
        self.assertIn('provider>=1,<2',json.loads(m.inspect_local(self.root,src))['compatibility_gaps'])
        m.install(self.root,src)
        with self.assertRaisesRegex(ValueError,'provider>=1,<2'):
            m.enable(self.root,'consumer')
        self.assertNotIn('provider',m._active)

    def test_declared_requirement_checked_before_code(self):
        src = "__id__='plain'\n__name__='Plain'\n__requirements__=['axgram-nonexistent-xyz>=7']\nraise AssertionError()"
        m.install(self.root,src)
        with self.assertRaisesRegex(ValueError,'axgram-nonexistent-xyz'):
            m.enable(self.root,'plain')
        self.assertFalse(m._runtime(self.root).get('loading'))

    def test_extras_and_markers(self):
        req = split_requirements("demo[a,b]>=1,<3,other; python_version not in '2,3.2', last")
        self.assertEqual(req,["demo[a,b]>=1,<3","other; python_version not in '2,3.2'","last"])
        self.assertEqual(external_requirements(["demo[a]"], {"demo":"1","nested":"2"},
            {"demo":["nested[b]; extra=='a'", "bad; extra=='z'"],
             "nested":["demo[a]","dep>=2; extra=='b'"]}), ["dep>=2"])

    def test_no_remote_or_collision(self):
        with self.assertRaises(ValueError):
            external_requirements(["package @ https://example.invalid/x"],{}, {})
        with self.assertRaises(ValueError):
            pack({"metainfo.json":'{"id":"test","name":"Demo","requires":["other","other (3)"]}',
                  "main.py":"pass"})


    def test_plain_constraints(self):
        for value in ({"provider":"<2"}, ["provider (<2)"], "provider<2", "provider>=1,<2"):
            src = "__id__='plain'\n__name__='Plain'\n__dependencies__="+repr(value)+"\nraise AssertionError()"
            with tempfile.TemporaryDirectory() as root:
                m.set_unknown_sources(root,True)
                m.set_engine_enabled(root,True)
                m.install(root,sample("provider","3"))
                m.install(root,src)
                self.assertIn("provider",m.installed_compatibility(root,"plain"))
                with self.assertRaisesRegex(ValueError,"Requires provider"):
                    m.enable(root,"plain")
                self.assertFalse(m._active)

    def test_preflight_chain(self):
        m.install(self.root,"__id__='first'\n__name__='First'\nraise AssertionError('must not run')")
        m.install(self.root,"__id__='other'\n__name__='Other'\n__requirements__=['axgram-nonexistent-xyz']")
        m.install(self.root,"__id__='parent'\n__name__='Parent'\n__dependencies__=['first','other']")
        with self.assertRaisesRegex(ValueError,"axgram-nonexistent-xyz"):
            m.enable(self.root,"parent")
        self.assertFalse(m._active)


