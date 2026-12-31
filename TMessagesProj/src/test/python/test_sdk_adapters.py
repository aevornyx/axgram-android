import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from extera_utils.classes import Base, joverload, joverride, java_subclass
from markdown_utils import parse_markdown
from method_hooks import UI_METHODS
from plugin_compatibility import compatibility_gaps


class SDKTests(unittest.TestCase):
    def test_utf16(self):
        parsed = parse_markdown("\U0001f600 [\U0001f642](123) **ok** [url](https://example.org)")
        self.assertEqual(parsed.text, "\U0001f600 \U0001f642 ok url")
        self.assertEqual([(e.kind, e.offset, e.length) for e in parsed.entities],
                         [("CustomEmoji", 3, 2), ("Bold", 6, 2), ("TextUrl", 9, 3)])
        schema = SimpleNamespace(TL_messageEntityCustomEmoji=SimpleNamespace,
                                 TL_messageEntityTextUrl=SimpleNamespace)
        with patch.dict(sys.modules, {"org.telegram.tgnet": SimpleNamespace(TLRPC=schema)}):
            self.assertEqual(parsed.entities[0].to_tlrpc_object().document_id, 123)
            self.assertEqual(parsed.entities[2].to_tlrpc_object().url, "https://example.org")

    def test_invalid_markup(self):
        for text in ("[x](9223372036854775808)", "[x](0)", "**open", "[bad](file:///a)"):
            self.assertEqual(parse_markdown(text).text, text)

    def test_java_adapters(self):
        from extera_utils.classes import _web_listener
        _web_listener.cache_clear()
        self.addCleanup(_web_listener.cache_clear)
        chrome, web = object(), object()
        bridge = SimpleNamespace(client=lambda x: x, chrome=lambda x: x, Listener=object)
        with patch.dict(sys.modules, {
            "java": SimpleNamespace(dynamic_proxy=lambda *parents: object),
            "java.lang": SimpleNamespace(Object=object),
            "android.webkit": SimpleNamespace(WebViewClient=web, WebChromeClient=chrome),
            "one.axgram.core.settings": SimpleNamespace(AxWebCallbacks=bridge)
        }):
            @java_subclass(object, object)
            class Position(Base):
                def __init__(self, value):
                    self.value = value

                @joverride()
                def run(self):
                    return self.value

            self.assertEqual(Position.new_instance(init_args=[17]).java.run(), 17)

            @java_subclass(web)
            class Viewer(Base):
                @joverload("shouldOverrideUrlLoading", ["android.webkit.WebView", "java.lang.String"])
                def navigation(self, view, text):
                    return text == "test"

                @joverload("shouldOverrideUrlLoading", ["android.webkit.WebView", "android.webkit.WebResourceRequest"])
                def request(self, view, value):
                    return value is view

            viewer = Viewer.new_instance()
            self.assertTrue(viewer.java.navigate(None, "test"))
            self.assertFalse(viewer.java.navigate(None, "other"))
            self.assertTrue(viewer.java.request(web, web))
            self.assertFalse(viewer.java.request(web, chrome))

            @java_subclass(chrome)
            class Progress(Base):
                @joverload("onProgressChanged", ["android.webkit.WebView", "int"])
                def changed(self, view, progress):
                    self.value = progress

            obj = Progress.new_instance()
            obj.java.progress(None, 73)
            self.assertEqual(obj.value, 73)
            with self.assertRaises(NotImplementedError):
                java_subclass(str)(Base)

    def test_supported_imports(self):
        source = '__id__="demo"\n__name__="Demo"\nfrom markdown_utils import parse_markdown\nfrom extera_utils.classes import Base, joverride, unknown'
        self.assertEqual(compatibility_gaps(source), ["extera_utils.classes.unknown"])

    def test_options(self):
        events = {event for (owner, name, args), event in UI_METHODS.items()
                  if name == "addIf" and owner.endswith(".ItemOptions")}
        self.assertEqual(events, {"itemAddRed", "itemAddSimple", "itemAddDrawable"})

    def test_cache(self):
        import tempfile
        from zwylib import JsonCacheFile
        with tempfile.TemporaryDirectory() as root, patch("file_utils.get_files_dir", return_value=root), patch("file_utils.get_cache_dir", return_value=root):
            default = {}
            cache = JsonCacheFile("WhisperTranscriptions_data", default)
            cache.content["one"] = "value"
            cache.write()
            self.assertEqual(default, {})
            self.assertEqual(JsonCacheFile("WhisperTranscriptions_data", {}).content["one"], "value")
            with self.assertRaises(ValueError):
                JsonCacheFile("../escape", {})

    def test_ui_constants_only(self):
        from hook_utils import get_static_private_field
        self.assertIsNone(get_static_private_field(None, "APP_HASH"))
        foreign = SimpleNamespace(getDeclaredField=lambda key: self.fail(), getName=lambda: "org.telegram.messenger.BuildVars")
        self.assertIsNone(get_static_private_field(foreign, "VIEW_TYPE_TEXT_DETAIL"))
