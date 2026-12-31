import json
import tempfile
import unittest
from plugin_lab import analysis_report, compare_reports
import plugin_manager as m


class AnalysisEvidenceTests(unittest.TestCase):
    def test_analyzer_bundle_input(self):
        import io, zipfile, base64
        bundle=dict(sources={"main.py":"pass", "lib/a.py":"import os"},assets={
            "assets/a.dex":base64.b64encode(b"fixture").decode(),"photo.jpg":"not code"})
        data=m._analysis_input("",bundle)
        self.assertEqual(data,m._analysis_input("",bundle))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(set(archive.namelist()), {"main.py","lib/a.py","assets/a.dex"})
            self.assertEqual(archive.read("assets/a.dex"),b"fixture")

    def test_native_previous_source(self):
        from unittest.mock import patch
        src='__id__="auditcase"\n__name__="Test"\nimport requests\n'
        with tempfile.TemporaryDirectory() as root, patch.object(m,"_inspect_native",return_value={"rows":{}}) as check:
            m.set_unknown_sources(root,True)
            m.install(root,src)
            result=json.loads(m.inspect_for_install(root,src+"import os\n"))
            check.assert_called_once_with(src+"import os\n",None,(src,None))
            self.assertEqual(result["analysis"]["native"],{"rows":{}})
            m.set_static_analysis(root,False)
            m.inspect_for_install(root,src)
            self.assertEqual(check.call_count,1)

    def test_multi_file(self):
        r = analysis_report({"main.py":"raise AssertionError()", "sub/\u202etest.py":"from client_utils import send_message as send\nsend('never print this')"})
        self.assertEqual(r["findings"], ["messages"])
        self.assertNotIn("never print", json.dumps(r))
        self.assertEqual(r["report"]["artifacts"][1]["name"], "sub/test.py")
        evidence = r["report"]["findings"][0]["evidence"]
        self.assertEqual([e["location"] for e in evidence], [dict(artifact="1",line=n) for n in (1,2)])

    def test_bounded(self):
        report = analysis_report({str(i):"open('test')\n"*100 for i in range(3)})
        row = report["report"]["findings"][0]
        self.assertEqual(row["evidence_total"],300)
        self.assertEqual(len(row["evidence"]),8)

    def test_added_symbols_even_if_category_already_seen(self):
        first = analysis_report({"main.py":"import requests"})
        second = analysis_report({"main.py":"import socket, requests"})
        self.assertEqual(compare_reports(second, first)["new_findings"][0]["new_values"], ["socket"])
        self.assertFalse(compare_reports(first, second)["new_findings"])

    def test_limits(self):
        for text in ("eval('1')","bad syntax !"):
            self.assertTrue(analysis_report({"main.py":text})["incomplete"])
        self.assertTrue(analysis_report({"main.py":"pass"},True)["incomplete"])

    def test_update_preview(self):
        src = '__id__="auditcase"\n__name__="Audit"\nimport socket\nraise AssertionError()\n'
        with tempfile.TemporaryDirectory() as root:
            m.set_unknown_sources(root,True)
            m.install(root,src)
            result=json.loads(m.inspect_for_install(root,src+"open('private')\n"))
            self.assertEqual(result["analysis"]["diff"]["new_findings"][0]["rule"],"files")
            m.set_static_analysis(root,False)
            self.assertNotIn("analysis",json.loads(m.inspect_for_install(root,src)))
