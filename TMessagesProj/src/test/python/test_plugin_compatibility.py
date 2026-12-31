import unittest
from unittest.mock import patch

from plugin_compatibility import compatibility_gaps


class CompatibilityTests(unittest.TestCase):
    def gaps(self, source):
        return compatibility_gaps('__id__ = "test_deps"\n__name__ = "Test dependencies"\n' + source)

    def test_template_import_forms(self):
        root = "com.exteragram.messenger.plugins"
        package = root + ".ui.components.templates"
        self.assertEqual(self.gaps(f"""import {package} as templates
from {package} import UniversalView, UniversalFrameLayout
from {root}.hooks import MenuItemRecord
from {root}.catalog import PluginCategory
from {root}.ui.components import templates
from {package} import MissingView"""), [package + ".MissingView"])

    def test_reports_specific_foreign_classes_and_dependency(self):
        gaps = self.gaps("""
__dependencies__ = ["quantahut"]
from com.exteragram.messenger.plugins.ui import PluginsActivity, PluginSettingsActivity, UnavailableActivity
from file_utils import get_files_dir
from ui.quanta import MultiSelector
""")
        self.assertEqual(gaps, [
            "com.exteragram.messenger.plugins.ui.UnavailableActivity",
            "quantahut",
            "ui.quanta",
        ])

    @patch("plugin_compatibility.metadata.version", return_value="11.0.0")
    def test_checks_versions_and_skips_markers_for_other_platforms(self, version):
        gaps = self.gaps("""
__requirements__ = [
    "pillow>=11",
    "pillow>=12",
    "optional-package; python_version < '2'",
    "invalid requirement?",
]
""")
        self.assertEqual(gaps, ["invalid requirement?", "pillow>=12"])
        self.assertEqual(version.call_count, 2)

    def test_analysis_does_not_execute_plugin(self):
        self.assertEqual(self.gaps("raise AssertionError('must never run')"), [])

    def test_plugin_can_import_its_own_module(self):
        self.assertEqual(self.gaps("from test_deps import helper"), [])

    @patch("plugin_compatibility.metadata.version", return_value="1")
    def test_legacy_comma_separated_names_and_version_ranges(self, version):
        self.assertEqual(self.gaps('__requirements__ = "humanize, tinydb, cachetools"'), [])
        self.assertEqual([call.args[0] for call in version.call_args_list], ["humanize", "tinydb", "cachetools"])
        self.assertEqual(self.gaps('__requirements__ = "pillow>=2,<3"'), ["pillow>=2,<3"])
