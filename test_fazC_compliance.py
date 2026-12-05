"""Faz C tests: 3-way match, counterparty non-mixing, aging as_of, Ba-Bs TRY isolation, KDV ambiguous flag, 50k perf."""

from __future__ import annotations

from datetime import date
from io import BytesIO
import time
import unittest

from openpyxl import load_workbook

from compliance import (
    babs_report,
    export_aging_xlsx,
    kdv_declaration_reconcile,
    open_item_aging,
    three_way_match,
)


class FazCComplianceTests(unittest.TestCase):
    def test_three_way_match_statuses_and_same_amount_no_cross_mix(self) -> None:
        invs = [
            {"invoice_id": "ABC2026000000001", "supplier_vkn": "1111111111", "counterparty_title": "Alfa A.Ş.", "issue_date": "2026-10-05", "currency": "TRY", "payable_kurus": 100000},
            {"invoice_id": "ABC2026000000002", "supplier_vkn": "2222222222", "counterparty_title": "Beta Ltd.", "issue_date": "2026-10-05", "currency": "TRY", "payable_kurus": 100000},
            {"invoice_id": "ABC2026000000003", "supplier_vkn": "3333333333", "counterparty_title": "Gama A.Ş.", "issue_date": "2026-10-06", "currency": "TRY", "payable_kurus": 200000},
            {"invoice_id": "ABC2026000000004", "supplier_vkn": "4444444444", "counterparty_title": "Delta A.Ş.", "issue_date": "2026-10-07", "currency": "TRY", "payable_kurus": 50000},
        ]
        ledger = [{"document": "ABC2026000000001"}, {"document": "ABC2026000000002"}, {"document": "ABC2026000000003"}]
        bank = [
            {"date": "2026-10-06", "currency": "TRY", "amount_kurus": 100000, "description": "Havale Alfa A.Ş. 1111111111"},  # matches ONLY Alfa, NOT Beta!
            {"date": "2026-10-07", "currency": "TRY", "amount_kurus": 80000, "description": "Kısmi ödeme Gama A.Ş. 3333333333"},
            {"date": "2026-10-08", "currency": "TRY", "amount_kurus": 50000, "description": "Ödeme Delta A.Ş. 4444444444"},  # paid but unrecorded
            {"date": "2026-10-09", "currency": "TRY", "amount_kurus": 77700, "description": "Bilinmeyen havale"},
        ]
        res = three_way_match(invs, ledger, bank)
        by_id = {x["invoice_id"]: x["status"] for x in res["items"]}
        self.assertEqual(by_id["ABC2026000000001"], "kayıtlı ve ödenmiş")
        self.assertEqual(by_id["ABC2026000000002"], "kayıtlı ve açık")
        self.assertEqual(by_id["ABC2026000000003"], "kısmi ödeme")
        self.assertEqual(by_id["ABC2026000000004"], "ödenmiş ama kayıtsız")
        self.assertEqual(len(res["unmatched_bank"]), 1)

    def test_aging_babs_and_kdv_reconciliation(self) -> None:
        invs = [
            {"invoice_id": "I1", "supplier_vkn": "111", "issue_date": "2026-10-01", "due_date": "2026-10-15", "currency": "TRY", "tax_exclusive_kurus": 600000, "tax_amount_kurus": 120000, "payable_kurus": 720000, "deductible": True},
            {"invoice_id": "I2", "supplier_vkn": "111", "issue_date": "2026-10-05", "due_date": "2026-10-20", "currency": "EUR", "tax_exclusive_kurus": 900000, "tax_amount_kurus": 0, "payable_kurus": 900000, "deductible": None},
            {"invoice_id": "I3", "supplier_vkn": "222", "issue_date": "2026-10-10", "due_date": "2026-10-25", "currency": "TRY", "tax_exclusive_kurus": 200000, "tax_amount_kurus": 40000, "payable_kurus": 240000, "deductible": None},
        ]
        ag = open_item_aging(invs, set(), as_of=date(2026, 10, 31))
        self.assertEqual(len(ag["f16_findings"]), 3)
        wb = load_workbook(BytesIO(export_aging_xlsx(ag)))
        self.assertIn("Yaşlandırma", wb.sheetnames)

        # Ba-Bs: EUR excluded from TRY sum, 111 above 500000, 222 below
        bb = babs_report(invs, "2026-10", counterparty_babs={"111": 550000})
        self.assertEqual(len(bb["above_threshold"]), 1)
        self.assertEqual(bb["above_threshold"][0]["diff_kurus"], 50000)
        self.assertEqual(len(bb["foreign_currency_separate"]), 1)

        # KDV: ambiguous invoice I3 (deductible=None) MUST NOT enter deductible_sum!
        kdv = kdv_declaration_reconcile(invs, declared_kdv_kurus=150000, period_ym="2026-10")
        self.assertEqual(kdv["deductible_sum_kurus"], 120000)
        self.assertEqual(kdv["delta_kurus"], 30000)
        self.assertEqual(kdv["ambiguous_count"], 1)
        self.assertIn("hüküm vermez", kdv["note"])

    def test_50000_invoices_and_50000_bank_rows_under_15s(self) -> None:
        invs = [
            {"invoice_id": f"ABC2026{i:09d}", "supplier_vkn": f"10000{(i % 100):05d}", "issue_date": "2026-10-10", "currency": "TRY", "payable_kurus": 10000 + i}
            for i in range(1, 50001)
        ]
        ledger = [{"document": f"ABC2026{i:09d}"} for i in range(1, 50001)]
        bank = [
            {"date": "2026-10-12", "currency": "TRY", "amount_kurus": 10000 + i, "description": f"Odeme ABC2026{i:09d}"}
            for i in range(1, 50001)
        ]
        t0 = time.perf_counter()
        res = three_way_match(invs, ledger, bank)
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(res["items"]), 50000)
        self.assertEqual(len(res["unmatched_bank"]), 0)
        self.assertLess(elapsed, 15.0)


if __name__ == "__main__":
    unittest.main()
