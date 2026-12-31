import unittest
from plugin_lab import read_metadata


class SDKImportContract(unittest.TestCase):
    base = '__id__="probe"\n__name__="Test"\n'

    def test_upstream_fields_without_execution(self):
        m = read_metadata(self.base + '__min_version__="12"\n__sdk_version__=">=1"\n__icon__="x"\nraise AssertionError()')
        self.assertEqual((m["__app_version__"],m["__sdk_version__"],m["__icon__"]), (">=12",">=1","x"))

    def test_explicit_version(self):
        m = read_metadata(self.base + '__min_version__="12"\n__app_version__="<14"')
        self.assertEqual(m["__app_version__"], "<14")

    def test_duplicate_identity_rejected(self):
        with self.assertRaises(ValueError):
            read_metadata(self.base + '__id__="other"')

    def test_upstream_localization(self):
        from elyxcore.localization import _resolve_description
        self.assertEqual(_resolve_description("{title} {missing}", {"en":{"title":"Hi"}}), "Hi missing")
