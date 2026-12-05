"""Faz 7 tests: counterparty package integrity, stale-data response warning, dedup, escalation, n<5 stats."""

from __future__ import annotations

import base64
from datetime import date
from io import BytesIO
import unittest

from openpyxl import load_workbook

from control import compare
from followup import counterparty_stats, log_reminder_event, overdue_and_escalation
from package import build_counterparty_package, import_counterparty_response
from sources import inspect as inspect_source

MAP = {"title": 0, "account": 1, "date": 2, "document": 3, "debit": 4, "credit": 5, "currency": 6}


def _mk_csv(rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": "p.csv", "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class Faz7PackageFollowupTests(unittest.TestCase):
    def test_package_amounts_response_stale_and_dedup(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        sa = inspect_source(state, _mk_csv([["Mavi AŞ", "0001", "10.10.2026", "F1", "900,00", "0", "TRY"]]), "import")["id"]
        sb = inspect_source(state, _mk_csv([["Mavi AŞ", "0001", "10.10.2026", "F1", "850,00", "0", "TRY"]]), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        out = build_counterparty_package(state, run["id"], "0001", actor="hasan", due_date="2026-10-20")
        wb = load_workbook(BytesIO(out["xlsx"]))
        ws = wb["Mutabakat Paketi"]
        self.assertEqual(ws["C5"].value, 900.0)
        self.assertEqual(ws["D5"].value, 850.0)
        self.assertEqual(ws["E5"].value, 50.0)
        self.assertIn(b"mutabakat-paketi.xlsx", out["eml"])
        self.assertIn("Mavi AŞ", out["html"])

        # Mutate run data after package send -> stale warning must trigger!
        run["results"][0]["delta"] = 6000
        resp = import_counterparty_response(state, out["package"]["id"], "itiraz", 85000, actor="hasan", note="Fark var")
        self.assertTrue(resp["amount_mismatch"])
        self.assertEqual(resp["data_changed_warning"], "Gönderilen veriyle güncel veri farklı")

        # Duplicate identical response rejected
        with self.assertRaises(ValueError):
            import_counterparty_response(state, out["package"]["id"], "itiraz", 85000, actor="hasan", note="Fark var")

    def test_overdue_escalation_and_stats_n_lt_5_guard(self) -> None:
        state: dict = {
            "packages": {
                f"p{i}": {
                    "id": f"p{i}", "token": "0001", "title": "Mavi AŞ", "currency": "TRY",
                    "expected_delta_kurus": 5000, "created_at": "2026-10-01T10:00:00+03:00",
                    "last_activity_at": "2026-10-05T10:00:00+03:00",
                    "due_date": "2026-10-10" if i == 0 else "2026-10-25",
                    "status": "mutabık" if i > 0 else "gönderildi",
                }
                for i in range(4)
            }
        }
        # n = 4 < 5 -> yetersiz veri, no acceptance_rate
        s4 = counterparty_stats(state, "0001")["by_currency"]["TRY"]
        self.assertEqual(s4["status"], "yetersiz veri")
        self.assertIsNone(s4["acceptance_rate"])

        # Add 5th package -> acceptance_rate computed
        state["packages"]["p4"] = {
            "id": "p4", "token": "0001", "title": "Mavi AŞ", "currency": "TRY",
            "expected_delta_kurus": 0, "created_at": "2026-10-01T10:00:00+03:00",
            "last_activity_at": "2026-10-03T10:00:00+03:00", "due_date": "2026-10-25", "status": "mutabık",
        }
        s5 = counterparty_stats(state, "0001")["by_currency"]["TRY"]
        self.assertEqual(s5["acceptance_rate"], 0.8)

        # Due date boundary: 2026-10-10 is due; on 2026-10-11 -> escalation_required
        q = overdue_and_escalation(state, today=date(2026, 10, 11))
        self.assertEqual(len(q["escalation_required"]), 1)
        self.assertEqual(q["escalation_required"][0]["label"], "eskalasyon gerekli")
        ev = log_reminder_event(state, "p0", actor="ayse")
        self.assertEqual(ev["action"], "hatırlatma")


if __name__ == "__main__":
    unittest.main()
