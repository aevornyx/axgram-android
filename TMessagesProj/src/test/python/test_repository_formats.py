import json
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import URLError
import plugin_catalog as catalog


class RepositoryFormatTest(unittest.TestCase):
    def test_equivalent(self):
        for value in ("github.com/a/b.git/tree/release/plugins",
                      "https://www.github.com/a/b/blob/release/plugins/extera-plugins.json"):
            self.assertEqual(catalog.index_url(value), "https://raw.githubusercontent.com/a/b/release/plugins/extera-plugins.json")
        self.assertIn("/a/b/HEAD/",catalog.index_url("github.com/a/b.git"))

    def test_reject(self):
        for value in ("https://github.com/a/b/blob/main/plugin.py", "https://github.com/a/.git",
                      "https://github.com/a/b/tree/../test", "http://example.org/extera-plugins.json",
                      "https://user@example.com/extera-plugins.json", "https://github.com/a/b?secret"):
            with self.assertRaises(ValueError):
                catalog.index_url(value)

    @patch("plugin_catalog.build_opener")
    def test_mirror_origin(self, build):
        mirror = "https://cdn.jsdelivr.net/gh/a/b@v1/plugins/"
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = mirror+"extera-plugins.json"
        response.read.return_value = json.dumps(dict(schema=1,name="Example",plugins=[
            dict(id="sample",name="A",version="2",category="Fun,Tools,Fun",file="a.plugin",
                 size=42,sha256="AB"*32)])).encode("utf-8-sig")
        build.return_value.open.side_effect = [URLError("timeout"), response]
        url = "github.com/a/b/tree/v1/plugins"
        out = catalog.fetch_index(url)
        self.assertEqual(out["url"],catalog.index_url(url))
        self.assertEqual(build.return_value.open.call_args.args[0].full_url,response.geturl())
        row = out["plugins"][0]
        self.assertEqual(row["category"], ["fun","tools"])
        self.assertEqual(row["file_url"],mirror+"a.plugin")
        self.assertEqual(row["sha256"],"ab"*32)

    @patch("plugin_catalog.build_opener")
    def test_no_mirror_for_private_query(self, build):
        build.return_value.open.side_effect=URLError("timeout")
        with self.assertRaises(URLError):
            catalog.fetch_index("https://raw.githubusercontent.com/a/b/v1/extera-plugins.json?key=example")
        self.assertEqual(build.return_value.open.call_count,1)
