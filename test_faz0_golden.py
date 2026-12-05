"""Faz 0: Golden regression tests locking README/KULLANIM-REHBERI expected results + core/ unit tests."""

from __future__ import annotations

import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from control import AMBIG, DIFF, MATCH, ONLY_A, ONLY_B, QUALITY, SCOPE, compare
from core import backup_database, day, fingerprint, key, money, normalized, now, read_file, transaction
from report import report
from sources import inspect as inspect_source
from tracking import follow, save_alias

EXAMPLES = Path(__file__).resolve().parent / "examples"

MOVEMENT_MAP = {
    "title": 0, "account": 1, "tax_id": 2, "company": 3, "date": 4,
    "document": 5, "debit": 6, "credit": 7, "currency": 8, "status": 9, "opening": 10, "description": 11,
}
BALANCE_MAP = {
    "title": 0, "account": 1, "company": 2, "date": 3, "balance": 4, "currency": 5, "sequence": 6,
}


def _empty_state() -> dict:
    return {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}


def _load(state: dict, filename: str, *, heading: int = 1, kind: str = "movement",
          measure: str = "net", mapping: dict[str, int] = MOVEMENT_MAP, allow_partial: bool = False) -> str:
    raw = (EXAMPLES / filename).read_bytes()
    body = {
        "name": filename,
        "data": base64.b64encode(raw).decode(),
        "heading": heading,
        "kind": kind,
        "measure": measure,
        "date_field": "date",
        "mapping": mapping,
        "example": True,
        "allow_partial": allow_partial,
    }
    return inspect_source(state, body, "import")["id"]


def _base_spec(a_id: str, b_id: str = "", **overrides) -> dict:
    base = {
        "company": "Örnek Şirket",
        "a": a_id,
        "b": b_id,
        "start": "2026-10-01",
        "end": "2026-10-31",
        "a_start": "2026-10-01",
        "a_end": "2026-10-31",
        "b_start": "2026-10-01",
        "b_end": "2026-10-31",
        "bucket": "month",
        "group": "title",
        "sign": "debit",
        "currency": "",
        "statuses": "",
        "tax_scope": "",
        "opening": "exclude",
        "tolerance": "0",
        "confirm": True,
    }
    base.update(overrides)
    return base


class CoreUnitTests(unittest.TestCase):
    def test_money_day_normalized_and_fingerprint(self) -> None:
        self.assertEqual(money("1.234,50"), 123450)
        self.assertEqual(money(0.1 + 0.2), 30)
        with self.assertRaises(ValueError):
            money(12.345)
        self.assertEqual(day("05.10.2026"), "2026-10-05")
        self.assertEqual(day("2026-10-05"), "2026-10-05")
        self.assertEqual(normalized("İSTANBUL IŞIK"), "istanbul ışık")
        self.assertEqual(len(fingerprint(b"abc")), 64)
        self.assertEqual(len(key({"a": 1})), 24)
        self.assertIn("T", now())

    def test_read_file_and_db_helpers(self) -> None:
        raw = (EXAMPLES / "ORNEK-bakiye.csv").read_bytes()
        pages, sheet, header, rows = read_file("ORNEK-bakiye.csv", raw, heading=2)
        self.assertEqual(pages, ["CSV"])
        self.assertEqual(sheet, "CSV")
        self.assertEqual(header[0], "Unvan")
        self.assertEqual(len([r for r in rows if any(r[1])]), 4)
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "core.sqlite3"
            transaction(db, lambda s: s["sources"].setdefault("x", {"ok": True}), write=True)
            self.assertIsNotNone(backup_database(db))


class GoldenReadmeTests(unittest.TestCase):
    def _run_default(self) -> tuple[dict, dict, str, str]:
        state = _empty_state()
        a_id = _load(state, "ORNEK-kaynak-A.csv")
        b_id = _load(state, "ORNEK-kaynak-B.csv")
        run = compare(state, _base_spec(a_id, b_id))
        return state, run, a_id, b_id

    def test_mavi_as_plus_50_try(self) -> None:
        _, run, _, _ = self._run_default()
        mavi = next(r for r in run["results"] if r["token"] == "mavi aş")
        self.assertEqual((mavi["a"], mavi["b"], mavi["delta"], mavi["result"]), (90000, 85000, 5000, DIFF))

    def test_mavi_as_both_grouping_separates_0001_and_0002(self) -> None:
        state = _empty_state()
        a_id = _load(state, "ORNEK-kaynak-A.csv")
        b_id = _load(state, "ORNEK-kaynak-B.csv")
        run = compare(state, _base_spec(a_id, b_id, group="both"))
        acc2 = next(r for r in run["results"] if r["token"].endswith("/ 0002"))
        self.assertEqual((acc2["a"], acc2["b"], acc2["delta"], acc2["result"]), (20000, 20000, 0, MATCH))

    def test_deniz_ltd_minus_50_try(self) -> None:
        _, run, _, _ = self._run_default()
        deniz = next(r for r in run["results"] if r["token"] == "deniz ltd")
        self.assertEqual((deniz["a"], deniz["b"], deniz["delta"], deniz["result"]), (30000, 35000, -5000, DIFF))

    def test_kuzey_tekstil_ambiguous_then_matched_with_alias(self) -> None:
        state, run, a_id, b_id = self._run_default()
        kuzey = next(r for r in run["results"] if r["token"] == "kuzey tekstil")
        self.assertEqual(kuzey["result"], AMBIG)
        self.assertIn("kuzey tekstil ltd", kuzey["suggestion"])
        save_alias(state, {"company": "Örnek Şirket", "group": "title", "a": "Kuzey Tekstil", "b": "Kuzey Tekstil Ltd", "approved": True})
        run2 = compare(state, _base_spec(a_id, b_id))
        kuzey2 = next(r for r in run2["results"] if r["token"] == "kuzey tekstil")
        self.assertEqual((kuzey2["a"], kuzey2["b"], kuzey2["delta"], kuzey2["result"]), (5000, 5000, 0, MATCH))

    def test_sari_bakir_and_mercan_separate_single_source(self) -> None:
        _, run, _, _ = self._run_default()
        sari = next(r for r in run["results"] if r["token"] == "sarı bakır")
        mercan = next(r for r in run["results"] if r["token"] == "mercan tasarım")
        self.assertEqual(sari["result"], ONLY_A)
        self.assertEqual(mercan["result"], ONLY_B)

    def test_sedir_ofis_eur_and_usd_uncomparable(self) -> None:
        _, run, _, _ = self._run_default()
        sedirs = [r for r in run["results"] if r["token"] == "sedir ofis"]
        self.assertEqual({r["currency"] for r in sedirs}, {"EUR", "USD"})
        self.assertTrue(all(r["result"] == SCOPE for r in sedirs))

    def test_try_comparable_totals_net_zero_pos_65_neg_65(self) -> None:
        state, run, _, _ = self._run_default()
        rep = report(state, {"run": run["id"]})
        try_tot = next(t for t in rep["totals"] if t["currency"] == "TRY")
        self.assertEqual((try_tot["delta"], try_tot["positive"], try_tot["negative"]), (0, 6500, -6500))

    def test_b_coverage_starting_oct_10_blocks_comparison(self) -> None:
        state = _empty_state()
        a_id = _load(state, "ORNEK-kaynak-A.csv")
        b_id = _load(state, "ORNEK-kaynak-B.csv")
        run = compare(state, _base_spec(a_id, b_id, b_start="2026-10-10"))
        self.assertTrue(run["blocks"])
        self.assertTrue(all(r["result"] == SCOPE for r in run["results"]))

    def test_ornek_bakiye_running_and_snapshot_behavior(self) -> None:
        state = _empty_state()
        run_id_src = _load(state, "ORNEK-bakiye.csv", heading=2, kind="running", measure="balance", mapping=BALANCE_MAP)
        run = compare(state, _base_spec(run_id_src, "", opening="none", bucket="asof"))
        mavi = next(r for r in run["results"] if r["token"] == "mavi aş")
        self.assertEqual(mavi["a"], 91000)

        snap_src = _load(state, "ORNEK-bakiye.csv", heading=2, kind="snapshot", measure="balance", mapping=BALANCE_MAP)
        run_snap = compare(state, _base_spec(snap_src, "", opening="none", bucket="asof"))
        mavi_snap = next(r for r in run_snap["results"] if r["token"] == "mavi aş")
        self.assertEqual(mavi_snap["result"], QUALITY)

    def test_ornek_sorunlu_and_duzeltilmis_verification(self) -> None:
        state = _empty_state()
        with self.assertRaises(ValueError):
            _load(state, "ORNEK-sorunlu.csv", allow_partial=False)
        bad_id = _load(state, "ORNEK-sorunlu.csv", allow_partial=True)
        b_id = _load(state, "ORNEK-kaynak-B.csv")
        run_bad = compare(state, _base_spec(bad_id, b_id))
        self.assertTrue(all(r["result"] == QUALITY for r in run_bad["results"]))

        state2, run1, a_id, _ = self._run_default()
        b_fix = _load(state2, "ORNEK-kaynak-B-duzeltilmis.csv")
        run2 = compare(state2, _base_spec(a_id, b_fix))
        mavi = next(r for r in run1["results"] if r["token"] == "mavi aş")
        trk = follow(state2, {"run": run1["id"], "id": mavi["id"], "status": "Açıklandı veya kapatıldı",
                              "reason": "Düzeltme kaydı yapıldı", "corrected": True, "candidate": run2["id"]})
        self.assertEqual(trk["verification"], "Sonraki veride farkın kapandığı doğrulandı")


if __name__ == "__main__":
    unittest.main()
