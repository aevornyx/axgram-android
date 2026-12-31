import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest
import plugin_manager as manager
from plugin_compatibility import embedded_xposed


def fixture():
    # Type tables only, no executable code.
    data = bytearray(320)
    data[:8] = b"dex\n035\0"
    for offset, value in [(56,2),(60,112),(64,2),(68,120),(96,1),(100,128),
                          (112,160),(116,190),(120,0),(124,1),(128,0),(136,1)]:
        struct.pack_into("<I", data, offset, value)
    for pos, name in [(160,b"Lexample/Listener;"),(190,b"Lde/robv/android/xposed/XC_MethodHook;")]:
        data[pos] = len(name)
        data[pos+1:pos+1+len(name)] = name
    return 'from dalvik.system import InMemoryDexClassLoader\nDEX_B64 = ' + repr(base64.b64encode(data).decode())


class ChannelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = directory.name

    def page(self, files, previous="", offset=0):
        items = []
        for i, (key, date) in enumerate(files):
            f = Path(self.root, f"sample{i}_{date}.txt")
            f.write_text(f'__id__="{key}"\n__name__="Test"\n__version__="{date}"\nraise AssertionError()')
            items.append(dict(file=str(f), size=f.stat().st_size, date=date))
        return manager.catalog_open_channel(self.root, "sample", "Sample", json.dumps(items), 0, previous, offset)

    def test_empty_pages_and_large_channel(self):
        state = self.page([], offset=999)
        for i in range(10):
            state = self.page([("plugin"+str(32*i+j), 400-i) for j in range(32)], state, 900-i*50)
            state = self.page([], state, 890-i*50)
        final = json.loads(manager.catalog_status(self.root, self.page([], state)))
        self.assertEqual(len(final["plugins"]), 320)
        self.assertEqual(final["next_offset"], 0)
        self.assertEqual(final["missing"], 0)

    def test_post_link_survives_bad_files(self):
        bad = [dict(file="", size=size, date=100, post=i+1, name="test.plugin")
               for i, size in enumerate([20, 0, 2000001])]
        state = manager.catalog_open_channel(self.root, "sample", "Sample", json.dumps(bad), 0, "", 75)
        final = json.loads(self.page([("good", 12)], state))
        self.assertEqual([x["post"] for x in final["unavailable"]], [1,2,3])
        self.assertEqual(final["plugins"][0]["id"], "good")
        self.assertEqual(final["missing"], 3)
        self.assertEqual(final["name"], "Sample")

    def test_sos_after_failed_start(self):
        root = Path(self.root)
        plugin = root / "example.plugin"
        plugin.write_bytes(b"keep")
        state = dict(enabled=True, enabled_plugins=["example"], loading="example", unknown_sources=False, custom="keep")
        manager._save_runtime(root, state)
        (root / "disable-on-start").touch()
        for attempt in range(2):
            new = manager._runtime(root)
            self.assertFalse(new["enabled"])
            self.assertEqual(new["enabled_plugins"], [])
            self.assertNotIn("loading", new)
            self.assertEqual(new["custom"], "keep")
            self.assertEqual(plugin.read_bytes(), b"keep")

    def test_sos_corrupt_runtime(self):
        root = Path(self.root)
        (root / "runtime.json").write_bytes(b"{")
        (root / "disable-on-start").touch()
        self.assertFalse(manager._runtime(root)["enabled"])
        self.assertEqual(manager._runtime(root)["enabled_plugins"], [])

    def test_merge_and_deduplicate(self):
        first = self.page([("sample"+str(i), i+100) for i in range(32)], offset=83)
        second = self.page([("sample0", 10), ("sample1", 500), ("extra", 1)], first, 20)
        result = json.loads(self.page([], second))
        records = {row["id"]:row["version"] for row in result["plugins"]}
        self.assertEqual(len(records), 33)
        self.assertEqual(records["sample0"], "100")
        self.assertEqual(records["sample1"], "500")
        self.assertEqual(result["next_offset"], 0)
        self.assertEqual(json.loads(manager.catalog_sources(self.root))[0]["count"], 33)

    def test_scan_empty_pages_and_stale_cursor(self):
        first = self.page([("first", 101)], offset=100)
        middle = self.page([], first, 80)
        for offset in (80, 90, -1):
            with self.assertRaisesRegex(ValueError, "cursor"):
                self.page([], middle, offset)
        last = json.loads(self.page([("last", 30)], middle, 0))
        self.assertEqual([x["id"] for x in last["plugins"]], ["first", "last"])

    def test_category_formats(self):
        from plugin_lab import read_metadata
        for value in ('" Fun, fun, Tools, libraries, chats"', '["FUN", "", "Tools", "libraries"]'):
            metadata = read_metadata('__id__="fixture"\n__name__="Fixture"\n__category__=' + value)
            self.assertEqual(metadata["__category__"], ["fun", "tools", "libraries"])

    def test_long_scan_resumes_after_partial_results(self):
        previous = ""
        for page in range(32):
            rows = [("item"+str(page*32+i), 5000-page*32-i) for i in range(32)]
            previous = self.page(rows, previous, 1000-page)
            if page == 10:
                snapshot = json.loads(previous)
                self.assertEqual(len(snapshot["plugins"]), 352)
                self.assertEqual(snapshot["next_offset"], 990)
        final = json.loads(self.page([("item0", 10)], previous, 0))
        self.assertEqual(len(final["plugins"]), 1024)
        self.assertEqual(final["plugins"][0]["version"], "5000")
        self.assertEqual(final["next_offset"], 0)

    def test_channel_boundary(self):
        with self.assertRaises(ValueError):
            manager.catalog_open_channel(self.root,"other","Other","[]",0,self.page([]),42)

    def test_missing_superclass_before_import(self):
        src = '__id__="fixture"\n__name__="Fixture"\n' + fixture()
        self.assertTrue(embedded_xposed(src))
        manager.set_unknown_sources(self.root, True)
        manager.set_engine_enabled(self.root, True)
        manager.install(self.root,src)
        with self.assertRaisesRegex(ValueError,"XC_MethodHook"):
            manager.enable(self.root,"fixture")
        entry = json.loads(manager.plugins(self.root))[0]
        self.assertFalse(entry["enabled"])
        self.assertTrue(entry["requires_xposed"])

    def test_malformed_and_plain(self):
        self.assertFalse(embedded_xposed('loader="DexClassLoader"\ndata="ZGV4'+"A"*800+'"'))
        self.assertFalse(embedded_xposed('note="XC_MethodHook"'))
