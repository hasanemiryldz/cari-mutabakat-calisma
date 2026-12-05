"""Faz D E2E tests: deterministic seed_v2 reproducibility + D01-D31 full end-to-end verification."""

from __future__ import annotations

import base64
from contextlib import closing
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from closing import closing_readiness
from compliance import babs_report, kdv_declaration_reconcile, open_item_aging, three_way_match
from control import MATCH, SCOPE, compare
from core.store import append_event, connect, ensure_workspace, export_backup_v2, restore_backup_v2, verify_event_chain
from einvoice import import_einvoice
from followup import overdue_and_escalation
from intake import analyze_intake
from invoices import check_invoices
from metrics import compute_pilot_metrics
from migrate_legacy import migrate_legacy_db
from package import build_counterparty_package, import_counterparty_response
from reasons import build_run_index, classify_finding
from resolver import build_run_cards
from seed_v2 import COMPANY, generate_demo_v2
from sources import inspect as inspect_source
from tracking import follow

MAP = {"title": 0, "account": 1, "tax_id": 2, "company": 3, "date": 4, "document": 5, "debit": 6, "credit": 7, "currency": 8, "status": 9, "opening": 10, "description": 11}


class FazDDemoE2ETests(unittest.TestCase):
    def test_seed_v2_reproducible_and_full_e2e_chain(self) -> None:
        with TemporaryDirectory() as t1, TemporaryDirectory() as t2:
            r1 = generate_demo_v2(Path(t1), seed=202611)
            r2 = generate_demo_v2(Path(t2), seed=202611)
            self.assertEqual(r1["digest"], r2["digest"])
            self.assertGreaterEqual(r1["xml_count"], 30)
            self.assertEqual(r1["scenario_count"], 31)

            base = Path(t1)
            meta = json.loads((base / "demo_scenarios.json").read_text(encoding="utf-8"))

            # 1. Load A & B statements and run October control (D01-D12)
            state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
            for name in ("A-ekstre-3donem.csv", "B-ekstre-3donem.csv"):
                raw = (base / name).read_bytes()
                inspect_source(state, {
                    "name": name, "data": base64.b64encode(raw).decode(), "heading": 1,
                    "kind": "movement", "measure": "net", "date_field": "date", "mapping": MAP, "example": True,
                }, "import")
            s_ids = list(state["sources"].keys())
            run = compare(state, {
                "company": COMPANY, "a": s_ids[0], "b": s_ids[1],
                "start": "2026-10-01", "end": "2026-10-31",
                "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
                "bucket": "month", "group": "account", "sign": "debit", "opening": "exclude", "tolerance": "0", "confirm": True,
            })
            idx = build_run_index(state, run)
            by_tok = {r["token"]: r for r in run["results"] if r["currency"] == "TRY"}

            # D01 clean -> MATCH, 0 reasons
            self.assertEqual(by_tok["0001"]["result"], MATCH)
            self.assertEqual(classify_finding(state, run, by_tok["0001"], run_index=idx), [])
            # D02..D10 reason checks
            self.assertEqual(classify_finding(state, run, by_tok["0002"], run_index=idx)[0]["code"], "tek_tarafli_belge")
            self.assertEqual(classify_finding(state, run, by_tok["0003"], run_index=idx)[0]["code"], "tutar_farki")
            self.assertEqual(classify_finding(state, run, by_tok["0004"], run_index=idx)[0]["code"], "ters_isaret")
            self.assertEqual(classify_finding(state, run, by_tok["0005"], run_index=idx)[0]["code"], "mukerrer_belge")
            self.assertEqual(classify_finding(state, run, by_tok["0006"], run_index=idx)[0]["code"], "donem_kaymasi")
            self.assertEqual(classify_finding(state, run, by_tok["0009"], run_index=idx)[0]["code"], "bire_cok_toplam")
            self.assertEqual(classify_finding(state, run, by_tok["0010"], run_index=idx)[0]["code"], "kdv_orani_farki")
            # D07 EUR/USD -> SCOPE
            d07 = [r for r in run["results"] if r["token"] == "0007"]
            self.assertTrue(all(r["result"] == SCOPE for r in d07))

            # 2. Resolution cards
            cards = build_run_cards(state, run)
            self.assertEqual(len(cards), len(run["results"]))

            # 3. Dirty CSV (D13)
            dirty_lines = (base / "kirli-ekstre.csv").read_text(encoding="utf-8").splitlines()[1:]
            dirty_rows = [{"number": i, "cells": ln.split(";"), "formula_cols": []} for i, ln in enumerate(dirty_lines, 2)]
            intake_res = analyze_intake(dirty_rows, {"title": 0, "tax_id": 2, "date": 4, "debit": 6})
            self.assertEqual(len(intake_res["rejected"]), 1)  # ambiguous 1.234 rejected

            # 4. Invoice control (D16-D28) + XML import
            xml_files = sorted((base / "xml").glob("*.xml"))
            self.assertGreaterEqual(len(xml_files), 30)
            import_einvoice(state, xml_files[0].read_bytes(), company_vkn=meta["company_vkn"])
            inv_res = check_invoices(
                meta["invoices"],
                ledger_rows=[{"number": 1, "document": "FTR2026999999999", "debit": 10000, "currency": "TRY", "is_invoice": True}],
                as_of=date(2026, 10, 31), period_start="2026-10-01", period_end="2026-10-31",
            )
            codes = {f["code"] for f in inv_res["findings"]}
            for code in ("F02", "F03", "F05", "F06", "F08", "F09", "F10", "F11", "F12", "F14"):
                self.assertIn(code, codes, f"Demo missing {code}")

            # 5. 3-way match (D29), Aging (D26), Ba-Bs (D27), KDV (D28)
            bank_lines = (base / "banka.csv").read_text(encoding="utf-8").splitlines()[1:]
            bank_rows = [{"date": ln.split(";")[0], "currency": ln.split(";")[1], "amount_kurus": int(ln.split(";")[2]), "description": ln.split(";")[3]} for ln in bank_lines]
            tw = three_way_match(meta["invoices"], [{"document": meta["invoices"][0]["invoice_id"]}, {"document": meta["invoices"][1]["invoice_id"]}], bank_rows)
            self.assertEqual(len(tw["unmatched_bank"]), 1)
            ag = open_item_aging(meta["invoices"], set(), as_of=date(2026, 10, 31))
            self.assertGreaterEqual(len(ag["f16_findings"]), 1)
            bb = babs_report(meta["invoices"], "2026-10")
            self.assertGreaterEqual(len(bb["f17_findings"]), 1)
            kdv = kdv_declaration_reconcile(meta["invoices"], 400000, "2026-10")
            self.assertGreaterEqual(len(kdv["f18_findings"]), 1)

            # 6. Package -> Response -> Escalation (D14-D15)
            pkg = build_counterparty_package(state, run["id"], "0002", actor="hasan", due_date="2026-10-20")
            self.assertEqual(len(overdue_and_escalation(state, today=date(2026, 10, 25))["escalation_required"]), 1)
            import_counterparty_response(state, pkg["package"]["id"], "onay", 250000, actor="hasan")

            # 7. Closing readiness: "hazır değil" -> close all -> "hazır"
            cr_before = closing_readiness(state, COMPANY, "2026-10-31", today=date(2026, 10, 31))
            self.assertFalse(cr_before["ready"])
            for f in run["results"]:
                if f["result"] != MATCH:
                    follow(state, {"run": run["id"], "id": f["id"], "status": "Açıklandı veya kapatıldı", "reason": "Test kapatma"})
            cr_after = closing_readiness(state, COMPANY, "2026-10-31", today=date(2026, 10, 31))
            self.assertTrue(cr_after["ready"])

            # 8. D31: Legacy migration + v2 backup tamper rejection + pilot metrics
            mig = migrate_legacy_db(base / "eski-tek-blob.sqlite3", actor="hasan")
            self.assertEqual(mig["rows"], 1)
            bak = export_backup_v2(base / "eski-tek-blob.sqlite3")
            bak["tables"]["events"][0]["after_summary"] = "BOZUK"
            with self.assertRaises(ValueError):
                restore_backup_v2(base / "bad.sqlite3", bak, actor="hasan")
            m = compute_pilot_metrics([{"at": "2026-10-01T10:00:00+03:00", "action": "source:import"}, {"at": "2026-10-01T10:01:00+03:00", "action": "run:create"}])
            self.assertEqual(m["prep_seconds"], 60.0)


if __name__ == "__main__":
    unittest.main()
