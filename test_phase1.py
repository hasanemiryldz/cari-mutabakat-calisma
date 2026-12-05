import base64
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen

from openpyxl import load_workbook

from app import create_server
from control import compare
from explainer import explain_run, period_rollover, quick_inspect, quick_run, unexplained_report, unexplained_xlsx, UNEXPLAINED_ADVISORY
from sources import inspect as inspect_source

ANONIM = Path(__file__).resolve().parent / "examples" / "anonim"


def encode_csv(path):
    return {"name": path.name, "data": base64.b64encode(path.read_bytes()).decode()}


def csv_payload(name, rows):
    header = "Unvan;Cari kod;Vergi numarası;Şirket;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi;İşlem durumu;Devir kaydı;Açıklama\n"
    body = "\n".join(";".join(map(str, r)) for r in rows)
    return {"name": name, "data": base64.b64encode((header + body + "\n").encode("utf-8")).decode()}


class Phase1UnitTests(unittest.TestCase):
    def test_quick_inspect_and_explain_all_11_injected_types(self):
        state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        fa = encode_csv(ANONIM / "ANONIM-kaynak-A.csv")
        fb = encode_csv(ANONIM / "ANONIM-kaynak-B.csv")
        q = quick_inspect(state, {"file_a": fa, "file_b": fb})
        self.assertEqual(q["inferred"]["company"], "Örnek Şirket")
        self.assertEqual(q["inferred"]["start"], "2026-10-01")
        self.assertEqual(q["inferred"]["end"], "2026-10-31")
        self.assertEqual(q["inferred"]["opening"], "exclude")

        res = quick_run(state, {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True, "elapsed_ms": 1450})
        run = state["runs"][res["run"]["id"]]
        self.assertEqual(state["metrics"]["first_value"][-1]["elapsed_ms"], 1450)

        exps = explain_run(state, run)["by_id"]
        by_token = {(r["token"], r["currency"]): exps[r["id"]] for r in run["results"]}

        self.assertEqual(by_token[("00103", "TRY")]["primary_type"], "tek_taraf_a")
        self.assertEqual(by_token[("00105", "TRY")]["primary_type"], "tek_taraf_b")
        self.assertEqual(by_token[("00107", "TRY")]["primary_type"], "farkli_tutar")
        self.assertTrue(by_token[("00107", "TRY")]["hypotheses"][0].get("digit_transposition"))
        self.assertEqual(by_token[("00109", "TRY")]["primary_type"], "mukerrer")
        self.assertEqual(by_token[("00111", "TRY")]["primary_type"], "ters_isaret")
        self.assertEqual(by_token[("00113", "TRY")]["primary_type"], "donem_kaymasi")
        self.assertEqual(by_token[("00115", "TRY")]["primary_type"], "farkli_para_birimi")
        self.assertEqual(by_token[("00115", "EUR")]["primary_type"], "farkli_para_birimi")
        self.assertEqual(by_token[("00117", "TRY")]["primary_type"], "iade_iptal_cifti")
        self.assertEqual(by_token[("00119", "TRY")]["primary_type"], "belge_no_bicimi")
        self.assertEqual(by_token[("00121", "TRY")]["primary_type"], "aciklanamiyor")
        self.assertEqual(by_token[("00121", "TRY")]["unexplained_amount"], 41735)
        self.assertEqual(by_token[("00123", "TRY")]["primary_type"], "kombinasyon")
        self.assertTrue(by_token[("00123", "TRY")]["hypotheses"][0]["is_suggestion_only"])
        self.assertEqual(by_token[("00123", "TRY")]["unexplained_amount"], 144550)

        # Every hypothesis must carry the non-proof disclaimer
        for exp in exps.values():
            for h in exp["hypotheses"]:
                self.assertIn("kanıt", h["disclaimer"].lower())

        # Clean matched party has no spurious hypotheses
        self.assertEqual(by_token[("00101", "TRY")]["hypotheses"], [])

    def test_rollover_and_recurring_counterparty(self):
        state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        # Month 1 (Oct): 001 has only-A diff 1000, 002 has only-A diff 2000, 003 has only-A diff 500
        m1_a = csv_payload("m1_a.csv", [
            ["Alfa A.Ş.", "001", "111", "Demo", "10.10.2026", "FTR-1", "1.000,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Beta A.Ş.", "002", "222", "Demo", "10.10.2026", "FTR-2", "2.000,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Gama A.Ş.", "003", "333", "Demo", "10.10.2026", "FTR-3", "500,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
        ])
        m1_b = csv_payload("m1_b.csv", [
            ["Alfa A.Ş.", "001", "111", "Demo", "10.10.2026", "FTR-0", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
            ["Beta A.Ş.", "002", "222", "Demo", "10.10.2026", "FTR-0", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
            ["Gama A.Ş.", "003", "333", "Demo", "10.10.2026", "FTR-0", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
        ])
        q1 = quick_inspect(state, {"file_a": m1_a, "file_b": m1_b})
        r1 = quick_run(state, {"file_a": m1_a, "file_b": m1_b, "inferred": q1["inferred"], "example": True})

        # Month 2 (Nov): 001 closed (0 diff), 002 partially closed (1000 < 2000), 003 still open (500, same reason -> recurring!), 004 new
        m2_a = csv_payload("m2_a.csv", [
            ["Alfa A.Ş.", "001", "111", "Demo", "10.11.2026", "FTR-11", "1.000,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Beta A.Ş.", "002", "222", "Demo", "10.11.2026", "FTR-12", "1.000,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Gama A.Ş.", "003", "333", "Demo", "10.11.2026", "FTR-13", "500,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Delta A.Ş.", "004", "444", "Demo", "10.11.2026", "FTR-14", "750,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
        ])
        m2_b = csv_payload("m2_b.csv", [
            ["Alfa A.Ş.", "001", "111", "Demo", "10.11.2026", "FTR-11", "1.000,00", "0,00", "TRY", "İşlendi", "Hayır", "Satış"],
            ["Beta A.Ş.", "002", "222", "Demo", "10.11.2026", "FTR-00", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
            ["Gama A.Ş.", "003", "333", "Demo", "10.11.2026", "FTR-00", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
            ["Delta A.Ş.", "004", "444", "Demo", "10.11.2026", "FTR-00", "0,00", "0,00", "TRY", "İşlendi", "Hayır", "Boş"],
        ])
        q2 = quick_inspect(state, {"file_a": m2_a, "file_b": m2_b})
        r2 = quick_run(state, {"file_a": m2_a, "file_b": m2_b, "inferred": q2["inferred"], "example": True})

        roll = period_rollover(state, r2["run"]["id"])
        self.assertEqual([x["token"] for x in roll["closed"]], ["001"])
        self.assertEqual([x["token"] for x in roll["partially_closed"]], ["002"])
        self.assertEqual([x["token"] for x in roll["still_open"]], ["003"])
        self.assertEqual([x["token"] for x in roll["new_findings"]], ["004"])
        rec_tokens = {x["token"] for x in roll["recurring_parties"]}
        self.assertIn("003", rec_tokens)
        self.assertIn("002", rec_tokens)

    def test_unexplained_report_and_excel(self):
        state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        fa = encode_csv(ANONIM / "ANONIM-kaynak-A.csv")
        fb = encode_csv(ANONIM / "ANONIM-kaynak-B.csv")
        q = quick_inspect(state, {"file_a": fa, "file_b": fb})
        res = quick_run(state, {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True})
        rep = unexplained_report(state, {"run": res["run"]["id"]})
        self.assertEqual(rep["advisory"], UNEXPLAINED_ADVISORY)
        self.assertGreaterEqual(len(rep["items"]), 2)
        blob = unexplained_xlsx(rep)
        wb = load_workbook(BytesIO(blob))
        ws = wb["Açıklanamayan Farklar"]
        self.assertEqual(ws["A3"].value, UNEXPLAINED_ADVISORY)


class Phase1HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.db = Path(self.tmp.name) / "p1.sqlite3"
        self.server = create_server(0, self.db)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/api/"
        self.config = json.loads(urlopen(self.base + "config", timeout=5).read())

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def post(self, endpoint, body, raw=False):
        req = Request(
            self.base + endpoint,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Kontrol-Token": self.config["token"]},
        )
        data = urlopen(req, timeout=10).read()
        return data if raw else json.loads(data)

    def test_quick_flow_and_unexplained_endpoints(self):
        fa = encode_csv(ANONIM / "ANONIM-kaynak-A.csv")
        fb = encode_csv(ANONIM / "ANONIM-kaynak-B.csv")
        q = self.post("quick-inspect", {"file_a": fa, "file_b": fb})
        run_res = self.post("quick-run", {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True, "elapsed_ms": 950})
        run_id = run_res["run"]["id"]

        result = self.post("result", {"id": run_id})
        self.assertTrue(any(r.get("explanation", {}).get("primary_type") == "donem_kaymasi" for r in result["results"]))

        roll = self.post("rollover", {"id": run_id})
        self.assertEqual(roll["run_id"], run_id)

        unexp = self.post("unexplained-report", {"run": run_id})
        self.assertEqual(unexp["advisory"], UNEXPLAINED_ADVISORY)
        xlsx_bytes = self.post("unexplained-xlsx", {"run": run_id}, raw=True)
        self.assertTrue(xlsx_bytes.startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()
