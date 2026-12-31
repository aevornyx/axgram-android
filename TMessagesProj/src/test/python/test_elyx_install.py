import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import plugin_manager as m
from elyxcore import _engine
from elyxcore._plugin import ElyxPlugin, ArchiveEncryptionError
from test_elyx import pack, sample

# Generated locally with 7-Zip from a two-file test plugin.
LOCKED = "UEsDBBQAAQAIANh+nF2ih2pxZgAAAGcAAAAHAAAAbWFpbi5weZB30BK/W+ReMqCGLFSLcFWZm8L7y+xl/zep5D28MpV2RGfI42VQM4WghWKsl1eBTDSJx1GZIwBY9sXHShaIpvj50s4KQPOcIYb6Sv6/Y5QAHDsE5lFnugT0ihP/RfRjtQx9qYI9LVBLAwQUAAEAAADYfpxdWVUEnDIAAAAmAAAADQAAAG1ldGFpbmZvLmpzb2485QTU49AGk9b2tS5DzKgK4wBaGe5nJzn44xcaCoTB/ABGam7dR1ZtHw0QbXRAswHo/lBLAQI/ABQAAQAIANh+nF2ih2pxZgAAAGcAAAAHACQAAAAAAAAAIAAAAAAAAABtYWluLnB5CgAgAAAAAAABABgAlUFAnsqW3QEAAAAAAAAAAAAAAAAAAAAAUEsBAj8AFAABAAAA2H6cXVlVBJwyAAAAJgAAAA0AJAAAAAAAAAAgAAAAiwAAAG1ldGFpbmZvLmpzb24KACAAAAAAAAEAGACVQUCeypbdAQAAAAAAAAAAAAAAAAAAAABQSwUGAAAAAAIAAgC4AAAA6AAAAAAA"


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.root = temp.name
        self.addCleanup(temp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root, True)
        m.set_unknown_sources(self.root, True)

    def test_channel_locked_archive(self):
        path=Path(self.root,"channel.elyx")
        raw=base64.b64decode(LOCKED)
        path.write_bytes(raw)
        files=json.dumps([dict(file=str(path),name="Example.elyx",size=len(raw),date=100)])
        first=m.catalog_open_channel(self.root,"channel","Test",files,0,"",100)
        page=json.loads(m.catalog_open_channel(self.root,"channel","Test",files,0,first,0))
        self.assertEqual(page["missing"],0)
        row, = page["locked"]
        self.assertEqual(row["name"],"Example.elyx")
        def preview(pwd):
            return json.loads(m.catalog_inspect_install(self.root,page["url"],json.dumps(row),pwd))
        self.assertTrue(preview(None)["password_required"])
        self.assertTrue(preview("wrong")["retry"])
        result=preview("fixture-pass")
        self.assertEqual(result["metadata"]["__id__"], "locked_sample")
        self.assertFalse(list(Path(self.root).glob("*.plugin")))
        self.assertNotIn("fixture-pass",json.dumps(result))
        path.write_bytes(b"x"*len(raw))
        with self.assertRaisesRegex(ValueError,"changed"):
            preview("fixture-pass")
        m.set_unknown_sources(self.root,False)
        with self.assertRaises(PermissionError):
            preview(None)

    def test_password_retry_and_restart(self):
        for pwd in (None, "bad"):
            result = json.loads(m.prepare_local_file(LOCKED, pwd))
            self.assertEqual(result, {"password_required":True, "retry":bool(pwd)})
            self.assertFalse(list(Path(self.root).glob("*.plugin")))
        source = json.loads(m.prepare_local_file(LOCKED, "fixture-pass"))["source"]
        self.assertNotIn("fixture-pass", source)
        self.assertEqual(json.loads(m.inspect_local(self.root, source))["__id__"], "locked_sample")
        m.install(self.root, source)
        m.enable(self.root, "locked_sample")
        m.dispatch_app_event(self.root, "STOP")
        self.assertIsNone(_engine.engine)
        m.dispatch_app_event(self.root, "START")
        self.assertEqual(m._active["locked_sample"].ok, 42)
        for f in Path(self.root).rglob("*"):
            if f.is_file():
                self.assertNotIn(b"fixture-pass", f.read_bytes())

    def test_archive_api(self):
        with ZipFile(io.BytesIO(base64.b64decode(LOCKED))) as z:
            with self.assertRaises(ArchiveEncryptionError):
                ElyxPlugin.read_metainfo(z)
            z.setpassword(b"fixture-pass")
            meta, strings = ElyxPlugin.read_metainfo(z)
            plugin = ElyxPlugin.from_archive(z)
        self.assertEqual(plugin.id, meta["id"])
        self.assertEqual(plugin.get_strings(), strings)
        self.assertEqual(plugin.get_metainfo()["name"], "Locked")
        self.assertIn("class Demo", plugin.get_file_content(path="main.py"))
        with self.assertRaises(FileNotFoundError):
            plugin.get_file_content(path="../runtime.json")

    def test_unload_after_native_failure(self):
        m.install(self.root, sample())
        m.enable(self.root, "example")
        env = _engine.engine.environments["example"]
        with patch.object(m.ax_native_ui, "close", side_effect=RuntimeError("test")):
            with self.assertRaisesRegex(RuntimeError, "test"):
                m.disable("example")
        self.assertTrue(env.closed)
        self.assertNotIn("example", _engine.engine.environments)
        m.enable(self.root, "example")
        self.assertIsNot(_engine.engine.environments["example"], env)

    def consumer(self, deps):
        return pack({"metainfo.json":json.dumps(dict(id="client_demo",name="Demo",requires=deps)),
                     "main.py":"from base_plugin import BasePlugin\nclass Demo(BasePlugin): pass"})

    def test_elyx_requirements_and_versions(self):
        link = "https://t.me/plugintests/123"
        src = self.consumer({"my_provider (2.1)": link})
        def status(source):
            return json.loads(m.inspect_local(self.root, source))["required_plugins"][0]
        self.assertEqual(status(src), dict(id="my_provider", constraint=">=2.1", state="missing", version="", link=link))
        m.install(self.root, sample("my_provider","2.0"))
        self.assertEqual(status(src)["state"], "outdated")
        src = self.consumer({"my_provider (1.0)":link})
        self.assertEqual(status(src)["state"], "installed")
        m.enable(self.root, "my_provider")
        self.assertEqual(status(src)["state"], "active")
        m.install(self.root, src)
        m.enable(self.root, "client_demo")
        self.assertIn("client_demo", m._active)

    def test_untrusted_link_not_exposed_and_duplicate_rejected(self):
        src = self.consumer({"example":"https://t.me.example.org/link"})
        self.assertFalse(json.loads(m.inspect_local(self.root,src))["required_plugins"][0]["link"])
        with self.assertRaises(ValueError):
            self.consumer({"example":"", "example (2)":"https://t.me/demo"})
