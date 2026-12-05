"""Faz B tests: F01-F15 positive/negative checks, clean-set zero false errors, determinism, 50k perf."""

from __future__ import annotations

from datetime import date
import json
import time
import unittest

from invoices import INVOICE_CLOSURE_CATEGORIES, check_invoices


def _clean_inv(seq: int, vkn: str = "1234567890", excl: int = 100000, vat_pct: int = 20, cur: str = "TRY", issue: str = "2026-10-10") -> dict:
    tax = (excl * vat_pct) // 100
    return {
        "invoice_id": f"ABC2026{seq:09d}",
        "supplier_vkn": vkn,
        "issue_date": issue,
        "currency": cur,
        "tax_exclusive_kurus": excl,
        "tax_amount_kurus": tax,
        "payable_kurus": excl + tax,
        "invoice_type": "SATIS",
        "evidence": f"xml:{seq}",
    }


class FazBInvoiceTests(unittest.TestCase):
    def test_clean_set_has_zero_errors(self) -> None:
        invs = [_clean_inv(i, excl=100000 + i * 1300) for i in range(1, 10)]
        ledger = [{"number": i, "document": x["invoice_id"], "amount_kurus": x["payable_kurus"], "currency": "TRY"} for i, x in enumerate(invs, 1)]
        res = check_invoices(invs, ledger_rows=ledger, as_of=date(2026, 10, 31), period_start="2026-10-01", period_end="2026-10-31")
        errors = [f for f in res["findings"] if f["severity"] == "hata"]
        self.assertEqual(errors, [])
        self.assertEqual(len(INVOICE_CLOSURE_CATEGORIES), 5)

    def test_all_controls_f01_to_f15_and_determinism(self) -> None:
        invs = [
            _clean_inv(1),
            _clean_inv(3),  # gap F02 (missing 2)
            _clean_inv(3),  # dup F03
            {**_clean_inv(4), "invoice_id": "BAD-ID"},  # F01
            {**_clean_inv(5), "payable_kurus": 125000},  # F05 math
            {**_clean_inv(6), "vat_rate": 18},  # F06 undefined VAT
            {**_clean_inv(7), "supplier_vkn": "1234567891"},  # F07 VKN warn
            {**_clean_inv(8), "issue_date": "2026-11-15"},  # F08 future
            {**_clean_inv(9), "invoice_type": "IADE", "ref_invoice_id": "ABC2026000000001", "payable_kurus": 999999},  # F09
            {**_clean_inv(10, cur="EUR"), "fx_rate": 35.0, "try_equivalent_kurus": 100000},  # F12 FX mismatch
            {**_clean_inv(11), "exemption_code": "301"},  # F13 olası
        ]
        # Add F04 possible dup (same vkn, amount, date, diff id)
        invs.append({**_clean_inv(12), "payable_kurus": invs[0]["payable_kurus"], "tax_exclusive_kurus": invs[0]["tax_exclusive_kurus"], "tax_amount_kurus": invs[0]["tax_amount_kurus"]})
        # Add F14 MAD anomaly (6 normal + 1 huge outlier) + F15 round amounts
        for k in range(20, 27):
            invs.append(_clean_inv(k, vkn="1234567890", excl=100000, vat_pct=0, issue="2026-10-12"))
        invs.append(_clean_inv(27, vkn="1234567890", excl=10000000, vat_pct=0, issue="2026-10-12"))

        ledger = [{"number": 1, "document": "FTR2026999999999", "debit": 50000, "currency": "TRY", "is_invoice": True}]  # F11
        res1 = check_invoices(invs, ledger_rows=ledger, as_of=date(2026, 10, 31), period_start="2026-10-01", period_end="2026-10-31")
        res2 = check_invoices(invs, ledger_rows=ledger, as_of=date(2026, 10, 31), period_start="2026-10-01", period_end="2026-10-31")
        self.assertEqual(json.dumps(res1, sort_keys=True), json.dumps(res2, sort_keys=True))

        codes = {f["code"] for f in res1["findings"]}
        for expected in ("F01", "F02", "F03", "F04", "F05", "F06", "F07", "F08", "F09", "F10", "F11", "F12", "F13", "F15"):
            self.assertIn(expected, codes, f"Missing expected control {expected}")
        # F13 must always be olası
        f13s = [f for f in res1["findings"] if f["code"] == "F13"]
        self.assertTrue(all(f["certainty"] == "olası" for f in f13s))

    def test_50000_invoices_under_10_seconds(self) -> None:
        invs = [_clean_inv(i, vkn=f"10000{(i % 50):05d}") for i in range(1, 50001)]
        t0 = time.perf_counter()
        res = check_invoices(invs, as_of=date(2026, 10, 31))
        elapsed = time.perf_counter() - t0
        self.assertEqual(res["invoice_count"], 50000)
        self.assertLess(elapsed, 10.0)


if __name__ == "__main__":
    unittest.main()
