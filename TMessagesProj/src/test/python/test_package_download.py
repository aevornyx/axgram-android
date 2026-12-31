import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import plugin_manager as m
import plugin_packages as packages
from test_dependency_contract import package


class PackageTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.root = d.name
        self.addCleanup(d.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)
        self.data = {}
        rows = []
        for v in ("1","2"):
            # Use a real RECORD, but no network or third party code in unit tests.
            with patch("test_dependency_contract.pack",side_effect=lambda files:files):
                files = package("demo",v)
            name = next(k for k in files if k.endswith(".whl"))
            data = self.data[v] = files[name]
            rows.append(("ax-fixture",v,name,hashlib.sha256(data).hexdigest(),len(data),["ax_fixture"],[]))
        index = patch.object(packages,"WHEELS",rows)
        index.start()
        self.addCleanup(index.stop)
        net = patch.object(packages,"fetch",side_effect=lambda row:self.data[row[1]])
        self.fetch = net.start()
        self.addCleanup(net.stop)

    def install(self,key="probe",spec="ax-fixture==1",deps=()):
        source = f"""__id__='{key}'
__name__='probe'
__requirements__={spec!r}
__dependencies__={list(deps)!r}
from base_plugin import BasePlugin
import ax_fixture
class Probe(BasePlugin):
    def value(self):
        return ax_fixture.answer
"""
        m.install(self.root,source)

    def approve(self,key="probe"):
        plan=json.loads(m.package_prompt(self.root,key))
        m.package_prompt(self.root,key,plan["token"])

    def test_preview_offline(self):
        self.install()
        self.assertEqual(json.loads(m.installed_compatibility(self.root,"probe")),[])
        self.assertEqual(json.loads(m.package_prompt(self.root,"probe"))["packages"],["ax-fixture 1"])
        with self.assertRaises(ValueError):
            m.enable(self.root,"probe")
        self.fetch.assert_not_called()
        self.assertFalse(m._active)

    def test_restart_and_unload(self):
        for v in "12":
            key="probe"+v
            self.install(key,"ax-fixture=="+v)
            self.approve(key)
            m.enable(self.root,key)
        m.set_engine_enabled(self.root,False)
        self.assertFalse(any(k.endswith(".ax_fixture") for k in sys.modules))
        m.set_engine_enabled(self.root,True)
        self.assertEqual([m._active["probe"+v].value() for v in "12"],[1,2])
        self.assertNotIn("ax_fixture",sys.modules)
        self.assertEqual(self.fetch.call_count,2)

    def test_stale_approval(self):
        self.install()
        token=json.loads(m.package_prompt(self.root,"probe"))["token"]
        with m._plugin_path(self.root,"probe").open("a") as f:
            f.write("\n# updated")
        with self.assertRaises(ValueError):
            m.package_prompt(self.root,"probe",token)
        self.fetch.assert_not_called()

    def test_nested_provider_dedup(self):
        self.install("helper")
        self.install(deps=["helper"])
        self.approve()
        m.enable(self.root,"probe")
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(m._active["helper"].value(),1)

    def test_corruption(self):
        self.install()
        self.approve()
        path=next((Path(self.root)/".wheel-cache").iterdir())
        path.write_bytes(b"x"*path.stat().st_size)
        with self.assertRaises(ValueError):
            m.enable(self.root,"probe")
        self.fetch.side_effect=lambda r:path.read_bytes()
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            self.approve()
        self.assertFalse(m._active)

    def test_no_download_on_conflict_or_url(self):
        for spec in (["ax-fixture<2","ax-fixture>=2"],["ax-fixture @ https://example.invalid/x"]):
            with self.assertRaises(ValueError):
                packages.resolve(spec)
        self.fetch.assert_not_called()

    def test_range_and_marker(self):
        rows=packages.resolve(["ax-fixture>=1,<3","absent; python_version < '3'"])
        self.assertEqual([r[1] for r in rows],["2"])
