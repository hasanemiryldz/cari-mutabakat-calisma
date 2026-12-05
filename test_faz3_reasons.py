"""Faz 3 tests: all reason classes, VAT ratio, 1-to-N cap safety, determinism, and closing taxonomy."""

from __future__ import annotations

import base64
import json
import unittest

from control import compare
from reasons import CLOSURE_CATEGORIES, classify_finding, validate_closure
from sources import inspect as inspect_source

MAP = {"title": 0, "account": 1, "date": 2, "document": 3, "debit": 4, "credit": 5, "currency": 6}


def _mk_csv(rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": "t.csv", "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class Faz3ReasonTests(unittest.TestCase):
    def _run(self, rows_a: list[list[str]], rows_b: list[list[str]]) -> tuple[dict, dict]:
        state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        sa = inspect_source(state, _mk_csv(rows_a), "import")["id"]
        sb = inspect_source(state, _mk_csv(rows_b), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        return state, run

    def test_all_reason_classes_and_determinism(self) -> None:
        a = [
            ["C1", "01", "10.10.2026", "D1", "100,00", "0", "TRY"],
            ["C1", "01", "10.10.2026", "D1", "100,00", "0", "TRY"],  # duplicate
            ["C2", "02", "10.10.2026", "D2", "120,00", "0", "TRY"],  # VAT 20% vs net 100
            ["C3", "03", "10.10.2026", "D3", "500,00", "0", "TRY"],  # reversed sign
            ["C4", "04", "30.10.2026", "D4", "300,00", "0", "TRY"],  # period shift
            ["C5", "05", "10.10.2026", "D5", "400,00", "0", "TRY"],  # 1-to-2 sum
        ]
        b = [
            ["C1", "01", "10.10.2026", "D1", "100,00", "0", "TRY"],
            ["C2", "02", "10.10.2026", "D2", "100,00", "0", "TRY"],
            ["C3", "03", "10.10.2026", "D3", "0", "500,00", "TRY"],
            ["C4", "04", "02.11.2026", "D4", "300,00", "0", "TRY"],
            ["C5", "05", "10.10.2026", "B1", "150,00", "0", "TRY"],
            ["C5", "05", "10.10.2026", "B2", "250,00", "0", "TRY"],
            ["C5", "05", "10.10.2026", "B3", "50,00", "0", "TRY"],  # makes C5 DIFF
        ]
        state, run = self._run(a, b)
        by_tok = {r["token"]: classify_finding(state, run, r) for r in run["results"]}
        self.assertEqual(by_tok["01"][0]["code"], "mukerrer_belge")
        self.assertEqual(by_tok["02"][0]["code"], "kdv_orani_farki")
        self.assertEqual(by_tok["02"][0]["certainty"], "olası")
        self.assertEqual(by_tok["03"][0]["code"], "ters_isaret")
        self.assertEqual(by_tok["04"][0]["code"], "donem_kaymasi")
        self.assertIn("bire_cok_toplam", [x["code"] for x in by_tok["05"]])

        # Determinism check
        by_tok2 = {r["token"]: classify_finding(state, run, r) for r in run["results"]}
        self.assertEqual(json.dumps(by_tok, sort_keys=True), json.dumps(by_tok2, sort_keys=True))

    def test_combination_cap_returns_aciklanamadi_without_timeout(self) -> None:
        a = [["Big", "99", "10.10.2026", f"A{i}", str(1000 + i), "0", "TRY"] for i in range(45)]
        b = [["Big", "99", "10.10.2026", f"B{i}", str(5000 + i), "0", "TRY"] for i in range(45)]
        state, run = self._run(a, b)
        out = classify_finding(state, run, run["results"][0])
        self.assertEqual(out[0]["code"], "aciklanamadi")

    def test_closure_taxonomy_validation(self) -> None:
        self.assertEqual(len(CLOSURE_CATEGORIES), 8)
        cat, txt = validate_closure("donem_kaymasi", "2 Kasım'da işlendi")
        self.assertEqual(cat, "donem_kaymasi")
        self.assertEqual(txt, "2 Kasım'da işlendi")
        with self.assertRaises(ValueError):
            validate_closure("gecersiz", "neden")
        with self.assertRaises(ValueError):
            validate_closure("diger", "   ")


if __name__ == "__main__":
    unittest.main()
