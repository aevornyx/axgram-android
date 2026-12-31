import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import plugin_manager as m

SRC="""__id__='axstorage'
__name__='Storage'
from base_plugin import BasePlugin
class Storage(BasePlugin):
    def on_plugin_unload(self):
        self.set_setting("stopped",True)
"""


class SettingsLifetime(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.root=d.name
        self.addCleanup(d.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)
        m.install(self.root,SRC)
        m.enable(self.root,"axstorage")
        self.p=m._active['axstorage']

    def test_isolated_copies(self):
        data={"key":[{"a":1}]}
        self.p.import_settings(data,False)
        data["key"].clear()
        self.p.get_setting("key")[0]["a"]=2
        self.p.export_settings()["key"].append(3)
        self.assertEqual(self.p.get_setting("key"),[{"a":1}])

    def test_concurrent_restart(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda i:self.p.set_setting(str(i),i),range(30)))
        m.disable("axstorage")
        m.enable(self.root,"axstorage")
        new=m._active["axstorage"]
        self.assertTrue(new.get_setting("stopped"))
        self.assertTrue(all(new.get_setting(str(i))==i for i in range(30)))
        with self.assertRaises(RuntimeError):
            self.p.set_setting("stale",True)

    def test_removed_instance_cannot_recreate_preferences(self):
        m.remove(self.root,"axstorage")
        with self.assertRaises(RuntimeError):
            self.p.import_settings({"stale":True})
        self.assertFalse(m._plugin_path(self.root,"axstorage").with_suffix(".json").exists())

    def test_storage_error_is_atomic(self):
        self.p.set_setting("key",1)
        with patch.object(m,"_write",side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.p.set_setting("key",2)
        self.assertEqual(self.p.get_setting("key"),1)
