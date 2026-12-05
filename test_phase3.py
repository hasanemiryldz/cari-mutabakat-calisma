from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen

from openpyxl import load_workbook

from app import create_server
from benchmark import benchmark_markdown, benchmark_xlsx, run_benchmark, SYNTHETIC_BANNER
import pilot_metrics as pm
from ubl_adapter import UnimplementedUblTrAdapter


class Phase3And4Tests(unittest.TestCase):
    def test_synthetic_benchmark_200plus_rows_and_outputs(self):
        res = run_benchmark(seed=202601)
        self.assertGreaterEqual(res["rows_a"], 200)
        self.assertGreaterEqual(res["rows_b"], 200)
        self.assertEqual(res["banner"], SYNTHETIC_BANNER)
        self.assertGreaterEqual(res["overall_accuracy"], 0.90)
        self.assertEqual(res["false_suggestion_rate"], 0.0)

        md = benchmark_markdown(res)
        self.assertIn(SYNTHETIC_BANNER, md)
        wb = load_workbook(BytesIO(benchmark_xlsx(res)))
        self.assertIn("Benchmark Sonuçları", wb.sheetnames)
        self.assertEqual(wb["Benchmark Sonuçları"]["A1"].value, SYNTHETIC_BANNER)

    def test_pilot_kpi_roi_and_jury_demo_flow(self):
        state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        demo = pm.load_jury_demo(state)
        self.assertEqual(len(demo["steps"]), 6)
        self.assertIn("Kurgusal", demo["label"])

        fix = pm.run_jury_verify_fix(state)
        self.assertGreaterEqual(len(fix["rollover"]["closed"]), 1)

        pm.record_pilot_kpi(state, {"label": "Test kontrol", "app_seconds": 12, "manual_seconds": 900, "verified_fixes": 3})
        summary = pm.pilot_summary(state, {"monthly_parties": 80, "manual_minutes_per_control": 20, "hourly_rate_tl": 500})
        self.assertIn("Tahmindir", summary["roi"]["label"])
        self.assertGreater(summary["roi"]["annual_savings_tl"], 0)

        wb = load_workbook(BytesIO(pm.pilot_summary_xlsx(summary)))
        self.assertIn("Pilot Sonuç Raporu", wb.sheetnames)

    def test_jury_demo_and_assets_http(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "jury.sqlite3"
            server = create_server(0, db)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                # Verify new JS assets are served with CSP header
                for asset in ("/", "/mvp.js", "/assistant.js"):
                    resp = urlopen(base + asset, timeout=5)
                    self.assertEqual(resp.status, 200)
                    self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

                cfg = json.loads(urlopen(base + "/api/config", timeout=5).read())
                req = Request(
                    base + "/api/jury-demo/load",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "X-Kontrol-Token": cfg["token"]},
                )
                demo = json.loads(urlopen(req, timeout=10).read())
                self.assertEqual(len(demo["steps"]), 6)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_ubl_tr_adapter_skeleton_raises_not_implemented(self):
        adapter = UnimplementedUblTrAdapter()
        self.assertTrue(adapter.can_handle("ornek.xml", b"<Invoice/>"))
        with self.assertRaises(NotImplementedError):
            adapter.parse_rows("ornek.xml", b"<Invoice/>")


if __name__ == "__main__":
    unittest.main()
