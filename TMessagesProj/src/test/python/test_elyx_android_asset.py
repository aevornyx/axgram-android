import base64
import io
import json
import unittest
import zipfile
from unittest.mock import patch

import ax_native_ui
import plugin_bundle
import plugin_manager


class AndroidAssets(unittest.TestCase):
    def archive(self, name="res/dex/classes.dex", data=None):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("refmap.json", json.dumps({"assets": "res"}))
            archive.writestr("metainfo.json", json.dumps({"id": "asset_demo", "name": "Demo"}))
            archive.writestr("main.py", "raise RuntimeError('import must never execute code')")
            header = bytes.fromhex("6465780a30333900") + bytes(24) + bytes.fromhex("700000007000000078563412") + bytes(68)
            archive.writestr(name, header if data is None else data)
        return output.getvalue()

    def test_requires_preview(self):
        with patch.object(ax_native_ui, "bridge", None), self.assertRaisesRegex(ValueError, "Unsupported executable"):
            plugin_bundle.prepare_bytes(self.archive())

    @patch.object(ax_native_ui, "bridge", object())
    def test_rejects_other_paths_and_malformed_headers(self):
        for name in ("classes.dex", "other/other.dex", "res/lib/classes2.dex", "res/dex/classes.jar", "res/dex/classes.so"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                plugin_bundle.prepare_bytes(self.archive(name))
        with self.assertRaisesRegex(ValueError, "Invalid Android"):
            plugin_bundle.prepare_bytes(self.archive(data=b"invalid"))

    @patch.object(ax_native_ui, "bridge", object())
    def test_asset_is_marked_native_and_kept_in_memory(self):
        source = plugin_bundle.prepare_bytes(self.archive())
        self.assertTrue(plugin_manager._uses_dex(source))
        asset = plugin_bundle.Assets(plugin_bundle.decode(source)).get("dex/classes.dex")
        self.assertEqual(len(asset.content_bytes()), 112)

    def test_many_small_resources(self):
        def bundle(count):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as archive:
                archive.writestr("metainfo.json", '{"id":"many","name":"Many"}')
                archive.writestr("main.py", "pass")
                for i in range(count):
                    archive.writestr(f"assets/{i}.txt","demo")
            return out.getvalue()
        data = plugin_bundle.decode(plugin_bundle.prepare_bytes(bundle(220)))
        self.assertEqual(len(data["assets"]),220)
        with self.assertRaisesRegex(ValueError, "Too many archive"):
            plugin_bundle.prepare_bytes(bundle(257))

    @patch.object(ax_native_ui, "bridge", object())
    def test_resource_root_dex(self):
        source=plugin_bundle.prepare_bytes(self.archive("res/core.dex"))
        self.assertTrue(plugin_manager._uses_dex(source))
