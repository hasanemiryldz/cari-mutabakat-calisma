"""Faz 2 tests: dirty money/date, formula isolation, VKN/TCKN checksums, 1000-row integration, bulk fix."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
import unittest

from openpyxl import load_workbook

from intake import (
    analyze_intake,
    apply_bulk_fix,
    canonical_title,
    export_remediation_xlsx,
    parse_dirty_date,
    parse_dirty_money,
    preview_bulk_fix,
    suggest_columns,
    validate_tckn,
    validate_vkn,
)


class Faz2IntakeTests(unittest.TestCase):
    def test_dirty_money_positive_and_negative_cases(self) -> None:
        self.assertEqual(parse_dirty_money("(100,00)")[0], -10000)
        self.assertEqual(parse_dirty_money("100,00-")[0], -10000)
        self.assertEqual(parse_dirty_money("₺ 1.250,50")[0], 125050)
        self.assertEqual(parse_dirty_money("1.250,50 TL")[0], 125050)
        self.assertEqual(parse_dirty_money("1,250.50 TRY")[0], 125050)
        self.assertEqual(parse_dirty_money(0.1 + 0.2)[0], 30)
        # Ambiguous single separator + 3 digits MUST fail without profile
        with self.assertRaises(ValueError):
            parse_dirty_money("1.234")
        with self.assertRaises(ValueError):
            parse_dirty_money("1,234")
        self.assertEqual(parse_dirty_money("1.234", profile="tr")[0], 123400)
        self.assertEqual(parse_dirty_money("1,234", profile="en")[0], 123400)
        with self.assertRaises(ValueError):
            parse_dirty_money(12.345)

    def test_dirty_dates_canonical_titles_and_checksums(self) -> None:
        self.assertEqual(parse_dirty_date("05-10-2026")[0], "2026-10-05")
        self.assertEqual(parse_dirty_date("20261005")[0], "2026-10-05")
        self.assertEqual(parse_dirty_date("05.10.2026 14:30:00")[0], "2026-10-05")
        self.assertEqual(parse_dirty_date(datetime(2026, 10, 5, 9, 15))[0], "2026-10-05")
        with self.assertRaises(ValueError):
            parse_dirty_date("05.10.26", allow_two_digit_year=False)
        self.assertEqual(parse_dirty_date("05.10.26", allow_two_digit_year=True)[0], "2026-10-05")

        self.assertEqual(canonical_title("Mavi Anonim Şirketi"), canonical_title("MAVİ A.Ş."))
        self.assertEqual(canonical_title("Deniz Limited Şirketi"), canonical_title("Deniz Ltd. Şti."))
        self.assertTrue(validate_tckn("10000000146"))
        self.assertFalse(validate_tckn("10000000147"))
        self.assertTrue(validate_vkn("1234567890"))
        self.assertFalse(validate_vkn("1234567891"))
        self.assertIn("title", suggest_columns(["Firma Adı", "Borç Tutarı", "Kayıt Tarihi"]))

    def test_formula_isolation_and_1000_row_bulk_remediation(self) -> None:
        mapping = {"title": 0, "date": 1, "debit": 2, "tax_id": 3}
        rows = []
        for i in range(1, 1001):
            if i % 20 == 0:
                rows.append({"number": i, "cells": ["Bozuk AŞ", "05.10.26", "1.234", "1234567890"], "formula_cols": []})
            elif i % 15 == 0:
                # Formula in UNMAPPED col 4 -> must be ignored!
                rows.append({"number": i, "cells": ["Temiz A.Ş.", "20261005", "₺ 500,00", "10000000146", "=1+1"], "formula_cols": [4]})
            elif i % 17 == 0:
                # Formula in MAPPED col 2 -> rejected unless accept_formula_cache=True
                rows.append({"number": i, "cells": ["Formül AŞ", "05-10-2026", "250,00", "10000000146"], "formula_cols": [2]})
            else:
                rows.append({"number": i, "cells": ["Mavi Anonim Şirketi", "05.10.2026 10:00", "(100,00)", "10000000146"], "formula_cols": []})

        res = analyze_intake(rows, mapping, accept_formula_cache=False)
        self.assertEqual(len(res["accepted"]) + len(res["warned"]) + len(res["rejected"]), 1000)

        prev = preview_bulk_fix(rows, mapping, accept_formula_cache=True)
        state: dict = {"sources": {"orig": {"rows": list(rows)}}}
        applied = apply_bulk_fix(state, "orig", rows, mapping, actor="hasan", accept_formula_cache=True)
        self.assertEqual(prev["changes"], applied["applied_changes"])
        # Original rows untouched
        self.assertEqual(state["sources"]["orig"]["rows"][0]["cells"][2], "(100,00)")

        wb = load_workbook(BytesIO(export_remediation_xlsx(state["cleaned_sources"][applied["cleaned_source_id"]]["rows"], applied["remaining_issues"])))
        self.assertIn("Temizlenmiş Satırlar", wb.sheetnames)
        self.assertIn("Kalan Sorunlar", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
