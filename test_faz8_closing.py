"""Faz 8 tests: closing readiness blockers, zero-mutation what-if simulation, and audit-only pilot metrics."""

from __future__ import annotations

import base64
from copy import deepcopy
from datetime import date
import unittest

from closing import closing_readiness
from control import compare
from metrics import compute_pilot_metrics, export_metrics_csv
from sources import inspect as inspect_source
from tracking import follow
from whatif import simulate_whatif

MAP = {"title": 0, "account": 1, "date": 2, "document": 3, "debit": 4, "credit": 5, "currency": 6}


def _mk_csv(rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": "c.csv", "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class Faz8ClosingWhatifMetricsTests(unittest.TestCase):
    def test_closing_readiness_blockers_and_ready_state(self) -> None:
        state: dict = {
            "sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {},
            "packages": {"p1": {"id": "p1", "company": "Demo", "title": "Alfa", "token": "01", "status": "gönderildi", "due_date": "2026-10-15"}},
        }
        # No run -> blocker
        r0 = closing_readiness(state, "Demo", "2026-10-31", today=date(2026, 10, 20))
        self.assertFalse(r0["ready"])
        self.assertEqual(r0["status"], "Mutabakat açısından hazır değil")
        self.assertEqual(len(r0["warnings"]), 1)

        sa = inspect_source(state, _mk_csv([["Alfa", "01", "10.10.2026", "F1", "100,00", "0", "TRY"]]), "import")["id"]
        sb = inspect_source(state, _mk_csv([["Alfa", "01", "10.10.2026", "F1", "90,00", "0", "TRY"]]), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        r1 = closing_readiness(state, "Demo", "2026-10-31", today=date(2026, 10, 20))
        self.assertFalse(r1["ready"])
        self.assertEqual(r1["open_diffs_by_currency"], {"TRY": 1000})

        # Close finding with reason -> ready!
        follow(state, {"run": run["id"], "id": run["results"][0]["id"], "status": "Açıklandı veya kapatıldı", "reason": "Düzeltildi"})
        r2 = closing_readiness(state, "Demo", "2026-10-31", today=date(2026, 10, 20))
        self.assertTrue(r2["ready"])
        self.assertEqual(r2["status"], "Mutabakat açısından hazır")

    def test_whatif_does_not_mutate_state(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        sa = inspect_source(state, _mk_csv([["Alfa", "01", "10.10.2026", "F1", "100,00", "0", "TRY"]]), "import")["id"]
        sb = inspect_source(state, _mk_csv([["Alfa", "01", "10.10.2026", "F1", "95,00", "0", "TRY"]]), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        snap = deepcopy(state)
        sim = simulate_whatif(state, run["id"], {"tolerance": "10,00"})
        self.assertTrue(sim["dry_run"])
        self.assertEqual(sim["changed_count"], 1)
        self.assertEqual(state, snap)

    def test_pilot_metrics_from_audit_events_and_empty_period(self) -> None:
        empty = compute_pilot_metrics([], period_prefix="2026-10")
        self.assertIsNone(empty["prep_seconds"])
        self.assertIsNone(empty["false_alarm_rate"])

        events = [
            {"at": "2026-10-01T10:00:00+03:00", "action": "source:import"},
            {"at": "2026-10-01T10:01:30+03:00", "action": "template:apply"},
            {"at": "2026-10-01T10:02:00+03:00", "action": "run:create"},
            {"at": "2026-10-01T10:05:00+03:00", "action": "follow:close", "category": "gereksiz_uyari", "from_card": True},
            {"at": "2026-10-01T10:07:00+03:00", "action": "follow:close", "category": "donem_kaymasi", "from_card": False},
            {"at": "2026-10-01T10:08:00+03:00", "action": "follow:verified"},
        ]
        m = compute_pilot_metrics(events, period_prefix="2026-10")
        self.assertEqual(m["prep_seconds"], 120.0)
        self.assertEqual(m["review_seconds"], 300.0)
        self.assertEqual(m["template_setup_seconds"], 30.0)
        self.assertEqual(m["false_alarm_rate"], 0.5)
        self.assertEqual(m["card_closure_rate"], 0.5)
        self.assertEqual(m["verified_fixes"], 1)
        self.assertIn("prep_seconds;120.0", export_metrics_csv(m))


if __name__ == "__main__":
    unittest.main()
