import sys
import unittest
from unittest.mock import patch
from importlib.metadata import PackageNotFoundError
from types import SimpleNamespace
import plugin_packages as packages
import plugin_bundle

def wheel(name,version,*children):
    return (name,version,"","",0,[name],list(children))


class ResolverTests(unittest.TestCase):
    def setUp(self):
        for mock in (patch("plugin_requirements.metadata.version",side_effect=PackageNotFoundError),
                     patch.object(packages,"fetch",side_effect=AssertionError("unexpected network"))):
            mock.start()
            self.addCleanup(mock.stop)

    def plan(self, catalog, requests, bundle=None):
        with patch.object(packages,"WHEELS",catalog):
            return {r[0]:r[1] for r in packages.resolve(requests,bundle)}

    def test_newest_incompatible(self):
        rows=[wheel("axlib","2","sub>=2"),wheel("axlib","1","sub<2"),wheel("sub","1")]
        self.assertEqual(self.plan(rows,["axlib"]),{"axlib":"1","sub":"1"})

    def test_diamond_and_no_orphan(self):
        rows=[wheel("axlib","2","orphan","shared>=3"),wheel("axlib","1","shared<2"),
              wheel("other","1","shared<2"),wheel("orphan","1"),wheel("shared","1"),wheel("shared","3")]
        self.assertEqual(self.plan(rows,["axlib","other"]),{"axlib":"1","other":"1","shared":"1"})

    def test_extras_and_cycles(self):
        rows=[wheel("axlib","2","addon>=2; extra=='full'"),wheel("axlib","1","addon; extra=='full'"),
              wheel("addon","1","axlib[full]")]
        self.assertEqual(self.plan(rows,["axlib[full]"]),{"axlib":"1","addon":"1"})
        self.assertEqual(self.plan(rows,["axlib"]),{"axlib":"2"})

    def test_locked_bundle_and_children(self):
        bundle={"included":{"fixed":"1"},"children":{"fixed":["helper"]}}
        rows=[wheel("axlib","1","fixed<2"),wheel("axlib","2","fixed>=2"),wheel("helper","1")]
        self.assertEqual(self.plan(rows,["axlib"],bundle),{"helper":"1","axlib":"1"})
        with self.assertRaises(ValueError):
            self.plan(rows,["axlib==2"],bundle)

    def test_deep_chain(self):
        rows=[wheel("axlib"+str(i),"1","axlib"+str(i+1)) for i in range(20)]
        rows.append(wheel("axlib20","1"))
        self.assertEqual(len(self.plan(rows,["axlib0"])),21)

    def test_namespaced_finder(self):
        src="""import sys, importlib.util
class Finder:
    def find_spec(self,name,path=None,target=None):
        if name==__name__+'.virtual':
            return importlib.util.spec_from_loader(name,self)
    def create_module(self,spec): return None
    def exec_module(self,mod): mod.value=42
sys.meta_path.append(Finder())
"""
        data=dict(meta={},refmap={},assets={},sources={"fixture.py":src})
        before=list(sys.meta_path)
        env=plugin_bundle.Environment(data,{"__id__":"finder_test","__extera_plugin_scope__":SimpleNamespace()},__import__)
        try:
            self.assertEqual(env.load("fixture.virtual").value,42)
            self.assertIs(env.import_module(env.prefix+"fixture.virtual",fromlist=("value",)),env.load("fixture.virtual"))
        finally:
            env.close()
        self.assertEqual(before,sys.meta_path)
        self.assertNotIn(env.prefix+"fixture.virtual",sys.modules)

class AssetTests(unittest.TestCase):
    def make(self,name,payload):
        from base64 import b64encode
        data=dict(meta={},refmap={},assets={},sources={"fixture/__init__.py":
            "from importlib.resources import files\nimport pkgutil\n"
            "data=files('fixture').joinpath('local','v.txt')\n"
            "other=pkgutil.get_data('fixture','local/v.txt')"},
            resources={'fixture/local/v.txt':b64encode(payload).decode()})
        env=plugin_bundle.Environment(data,{"__id__":name,"__extera_plugin_scope__":SimpleNamespace()},__import__)
        self.addCleanup(env.close)
        return env
    def test_isolated_assets_and_close(self):
        a,b=self.make("axres1",b"abc"),self.make("axres2",b"xyz")
        one,two=a.load("fixture"),b.load("fixture")
        self.assertEqual(one.data.read_text(),"abc")
        self.assertEqual(two.other,b"xyz")
        self.assertEqual(one.other,b"abc")
        a.close()
        with self.assertRaises(ImportError):
            one.data.read_bytes()
        self.assertEqual(two.data.read_bytes(),b"xyz")

    def test_path_and_read_only(self):
        env=self.make("axres3",b"test")
        root=env.importlib_view().resources.files("fixture")
        self.assertEqual([x.name for x in root.iterdir()],["local"])
        for invalid in ("../file","/tmp/file","C:/file","x\\y","a//b"):
            with self.assertRaises(ValueError):
                root.joinpath(invalid)
        with self.assertRaises(ValueError):
            (root/"local/v.txt").open("w")
        with self.assertRaises(FileNotFoundError):
            (root/"not_found").read_bytes()

class NestedVersionTests(unittest.TestCase):
    def test_isolate_nested_even_if_host_has_compatible_package(self):
        rows=[wheel("axparent","2","axchild>=1"),wheel("axchild","1"),wheel("axunrelated","1")]
        with patch.object(packages,"WHEELS",rows),patch("plugin_requirements.metadata.version",return_value="1"):
            self.assertEqual(packages.resolve(["axparent==2","axunrelated"]),rows[:2])
            self.assertEqual(packages.resolve(["axchild"]),[])
            self.assertEqual(packages.resolve([],{"included":{"axparent":"2"},"children":{"axparent":["axchild"]}}),rows[1:2])

    def test_no_override_of_explicit_pin_or_inactive_extra(self):
        rows=[wheel("axparent","2","axchild>=1","axunused;extra=='web'"),wheel("axchild","2"),wheel("axunused","1")]
        with patch.object(packages,"WHEELS",rows),patch("plugin_requirements.metadata.version",return_value="1"):
            self.assertEqual(packages.resolve(["axparent==2","axchild==1"]),rows[:1])
