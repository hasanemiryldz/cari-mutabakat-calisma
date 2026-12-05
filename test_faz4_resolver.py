"""Faz 4 tests: resolution cards, currency-separated prioritization, proven-only draft XLSX, 2000-card perf."""

from __future__ import annotations

import base64
from io import BytesIO
import time
import unittest

from openpyxl import load_workbook

from control import compare
from resolver import (
    DRAFT_DISCLAIMER,
    build_resolution_card,
    export_draft_journal_xlsx,
    load_playbook,
    prioritize_cards,
)
from sources import inspect as inspect_source

MAP = {"title": 0, "account": 1, "date": 2, "document": 3, "debit": 4, "credit": 5, "currency": 6}


def _mk_csv(rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": "r.csv", "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class Faz4ResolverTests(unittest.TestCase):
    def test_cards_prioritization_and_proven_only_draft_xlsx(self) -> None:
        state: dict = {
            "sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {},
            "desk": {"rules": {"r1": {"company": "Demo", "owner": "Mehmet Yılmaz"}}},
        }
        sa = inspect_source(state, _mk_csv([
            ["Alfa", "01", "10.10.2026", "F1", "120,00", "0", "TRY"],  # VAT diff -> olası
            ["Beta", "02", "10.10.2026", "F2", "500,00", "0", "TRY"],  # only A -> kanıtlı
            ["Gama", "03", "10.10.2026", "F3", "200,00", "0", "EUR"],  # only A EUR -> kanıtlı
        ]), "import")["id"]
        sb = inspect_source(state, _mk_csv([
            ["Alfa", "01", "10.10.2026", "F1", "100,00", "0", "TRY"],
        ]), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        cards = [build_resolution_card(state, run, f) for f in run["results"]]
        by_tok = {c["token"]: c for c in cards}
        self.assertEqual(by_tok["01"]["certainty"], "olası")
        self.assertFalse(by_tok["01"]["can_draft_journal"])
        self.assertEqual(by_tok["02"]["certainty"], "kanıtlı")
        self.assertEqual(by_tok["02"]["suggested_owner"], "Mehmet Yılmaz")

        grouped = prioritize_cards(cards)
        self.assertEqual(list(grouped.keys()), ["EUR", "TRY"])
        self.assertEqual([c["token"] for c in grouped["TRY"]], ["02", "01"])

        # Olası card rejected for draft journal
        with self.assertRaises(ValueError):
            export_draft_journal_xlsx([by_tok["01"]], approved=True)
        # Unapproved rejected
        with self.assertRaises(ValueError):
            export_draft_journal_xlsx([by_tok["02"]], approved=False)
        # Proven + approved succeeds with mandatory disclaimer
        blob = export_draft_journal_xlsx([by_tok["02"]], approved=True)
        wb = load_workbook(BytesIO(blob))
        self.assertEqual(wb["Düzeltme Taslağı"]["A1"].value, DRAFT_DISCLAIMER)

        # Missing playbook template raises safe ValueError
        bad_pb = {"version": 1, "templates": {}}
        with self.assertRaises(ValueError):
            build_resolution_card(state, run, run["results"][0], playbook=bad_pb)

    def test_2000_cards_under_2_seconds(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        rows_a = [[f"C{i}", f"{i:04d}", "10.10.2026", f"F{i}", str(100 + i), "0", "TRY"] for i in range(1, 2001)]
        rows_b = [["C1", "0001", "10.10.2026", "F1", "101", "0", "TRY"]]
        sa = inspect_source(state, _mk_csv(rows_a), "import")["id"]
        sb = inspect_source(state, _mk_csv(rows_b), "import")["id"]
        run = compare(state, {
            "company": "Perf", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        from resolver import build_run_cards
        pb = load_playbook()
        t0 = time.perf_counter()
        cards = build_run_cards(state, run, playbook=pb)
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(cards), 2000)
        self.assertLess(elapsed, 2.0)


if __name__ == "__main__":
    unittest.main()
