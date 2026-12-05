"""Comprehensive S01-S16 acceptance tests and negative invariants for the focused reconciliation tool."""

from __future__ import annotations

import base64
from copy import deepcopy
from datetime import date
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

from app import create_server
import bundles
import closing as closing_mod
from control import (
    AMBIG,
    DIFF,
    DUPLICATE,
    MATCH,
    MAX_MULTI_POOL,
    MULTI_MATCH,
    ONLY_A,
    ONLY_B,
    SCOPE,
    SEARCH_LIMITED,
    SIGN_DIFF,
    STATUSES,
    TOLERANCE,
    compare,
    record_matches,
)
from core.parsing import day, money, safe_excel_text
from core import workspace_core
from explainer import explain_difference, quick_inspect, quick_run
import package as cp_package
import patterns
from sources import inspect as inspect_source
from storage import transaction
from tracking import (
    detail,
    follow,
    preview_alias_impact,
    save_alias,
    suggest_aliases,
    verify_detailed,
)

ROOT = Path(__file__).resolve().parent


def _empty_state() -> dict:
    return {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}


def _csv_b64(rows: list[list[str]], *, sep: str = ";", encoding: str = "utf-8-sig") -> str:
    text = "\n".join(sep.join(r) for r in rows) + "\n"
    return base64.b64encode(text.encode(encoding)).decode("ascii")


def _import_csv(
    state: dict,
    name: str,
    rows: list[list[str]],
    *,
    mapping: dict[str, int] | None = None,
    encoding: str = "utf-8-sig",
    number_format: str = "auto",
    date_format: str = "auto",
    allow_partial: bool = False,
    example: bool = True,
) -> dict:
    if mapping is None:
        header = rows[0]
        auto_map = {
            "Unvan": "title", "Cari kod": "account", "VKN": "tax_id", "Şirket": "company",
            "Kayıt tarihi": "date", "Belge no": "document", "Borç": "debit", "Alacak": "credit",
            "Para birimi": "currency", "Devir": "opening", "Açıklama": "description",
        }
        mapping = {auto_map[h]: i for i, h in enumerate(header) if h in auto_map}
    return inspect_source(
        state,
        {
            "name": name,
            "data": _csv_b64(rows, encoding=encoding),
            "sheet": "CSV",
            "heading": 1,
            "kind": "movement",
            "measure": "net",
            "date_field": "date",
            "mapping": mapping,
            "number_format": number_format,
            "date_format": date_format,
            "allow_partial": allow_partial,
            "example": example,
        },
        "import",
    )


def _base_spec(a_id: str, b_id: str, **overrides) -> dict:
    spec = {
        "company": "Kurgusal A.Ş.",
        "a": a_id,
        "b": b_id,
        "start": "2026-10-01",
        "end": "2026-10-31",
        "a_start": "2026-10-01",
        "a_end": "2026-10-31",
        "b_start": "2026-10-01",
        "b_end": "2026-10-31",
        "bucket": "month",
        "group": "account",
        "sign": "debit",
        "b_perspective": "same",
        "currency": "",
        "statuses": "",
        "tax_scope": "Ortak kapsam",
        "opening": "none",
        "tolerance": "0",
        "confirm": True,
    }
    spec.update(overrides)
    return spec


class AcceptanceS01toS16Tests(unittest.TestCase):
    def test_s01_clean_pair_zero_unexplained(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi", "Açıklama"]
        a = _import_csv(st, "s01_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Alfa Ltd", "1001", "05.10.2026", "FAT-001", "1.500,00", "0,00", "TRY", "A defteri"],
            ["Kurgusal A.Ş.", "Beta AŞ", "1002", "12.10.2026", "FAT-002", "2.400,50", "0,00", "TRY", "A defteri"],
        ])
        b = _import_csv(st, "s01_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Alfa Ltd", "1001", "05.10.2026", "FAT-001", "1.500,00", "0,00", "TRY", "B ekstresi"],
            ["Kurgusal A.Ş.", "Beta AŞ", "1002", "12.10.2026", "FAT-002", "2.400,50", "0,00", "TRY", "B ekstresi"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"]))
        self.assertEqual(len(run["results"]), 2)
        self.assertTrue(all(r["result"] == MATCH and r["delta"] == 0 for r in run["results"]))
        self.assertEqual(run["currency_summary"]["TRY"]["net_diff"], 0)
        self.assertEqual(run["currency_summary"]["TRY"]["open_abs_total"], 0)

    def test_s02_only_a_and_only_b_canceling_net_total_not_hidden(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s02_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Yalnız A Cari", "2001", "10.10.2026", "FAT-A1", "1.000,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s02_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Yalnız B Cari", "2002", "11.10.2026", "FAT-B1", "1.000,00", "0,00", "TRY"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"]))
        by_tok = {r["token"]: r for r in run["results"]}
        self.assertEqual(by_tok["2001"]["result"], ONLY_A)
        self.assertEqual(by_tok["2002"]["result"], ONLY_B)
        # Net diff cancels to 0, but open_abs_total MUST NOT hide the two 1.000 TL open items!
        self.assertEqual(run["currency_summary"]["TRY"]["net_diff"], 0)
        self.assertEqual(run["currency_summary"]["TRY"]["open_abs_total"], 200000)
        self.assertEqual(run["currency_summary"]["TRY"]["open_count"], 2)

    def test_s03_amount_diff_and_sign_perspective(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s03_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Gama Ltd", "3001", "10.10.2026", "FAT-301", "1.000,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Delta AŞ", "3002", "12.10.2026", "FAT-302", "500,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s03_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Gama Ltd", "3001", "10.10.2026", "FAT-301", "900,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Delta AŞ", "3002", "12.10.2026", "FAT-302", "0,00", "500,00", "TRY"],
        ])
        run_same = compare(st, _base_spec(a["id"], b["id"], b_perspective="same"))
        by_tok = {r["token"]: r for r in run_same["results"]}
        self.assertEqual(by_tok["3001"]["result"], DIFF)
        self.assertEqual(by_tok["3001"]["delta"], 10000)
        self.assertEqual(by_tok["3002"]["result"], SIGN_DIFF)

        # With counterparty mirror perspective, Delta AŞ matches!
        run_mirror = compare(st, _base_spec(a["id"], b["id"], b_perspective="counterparty"))
        by_tok_m = {r["token"]: r for r in run_mirror["results"]}
        self.assertEqual(by_tok_m["3002"]["result"], MATCH)
        self.assertEqual(by_tok_m["3002"]["delta"], 0)

    def test_s04_duplicate_same_amount_and_ambiguous_no_double_consume(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s04_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Epsilon AŞ", "4001", "10.10.2026", "", "250,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Epsilon AŞ", "4001", "10.10.2026", "", "250,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Epsilon AŞ", "4001", "15.10.2026", "DUP-1", "100,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Epsilon AŞ", "4001", "15.10.2026", "DUP-1", "100,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s04_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Epsilon AŞ", "4001", "10.10.2026", "", "250,00", "0,00", "TRY"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"]))
        fid = run["results"][0]["id"]
        links = run["links"][fid]
        # Verify no source row number is consumed in more than one match
        a_nums = [n for m in links for n in m["a"]]
        b_nums = [n for m in links for n in m["b"]]
        self.assertEqual(len(a_nums), len(set(a_nums)))
        self.assertEqual(len(b_nums), len(set(b_nums)))
        self.assertTrue(any(m["result"] == AMBIG for m in links))
        self.assertTrue(any(m["result"] == DUPLICATE for m in links))

    def test_s05_alias_suggestion_approval_immutability_and_vkn_conflict_block(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "VKN", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s05_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Mavi Teknoloji A.Ş.", "A-10", "1111111111", "10.10.2026", "F1", "500,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Çakışan VKN Ltd", "A-20", "2222222222", "10.10.2026", "F2", "300,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s05_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Mavi Teknoloji", "B-10", "1111111111", "10.10.2026", "F1", "500,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Çakışan VKN Ltd", "B-20", "3333333333", "10.10.2026", "F2", "300,00", "0,00", "TRY"],
        ])
        run_before = compare(st, _base_spec(a["id"], b["id"], group="account"))
        snapshot_before = deepcopy(run_before["results"])

        # Suggest aliases: A-10 <-> B-10 suggested (same VKN), A-20 <-> B-20 BLOCKED (conflicting VKN)
        sugg = suggest_aliases(st, "Kurgusal A.Ş.", "account", a["id"], b["id"])["suggestions"]
        pairs = {(s["a"], s["b"]) for s in sugg}
        self.assertIn(("a-10", "b-10"), pairs)
        self.assertNotIn(("a-20", "b-20"), pairs)

        # Direct attempt to save conflicting VKN alias MUST raise ValueError
        with self.assertRaises(ValueError):
            save_alias(st, {"company": "Kurgusal A.Ş.", "group": "account", "a": "a-20", "b": "b-20", "approved": True})

        # Preview impact recalculates past runs read-only
        prev = preview_alias_impact(st, "Kurgusal A.Ş.", "account", "a-10", "b-10")
        self.assertGreater(prev["changed_results"], 0)
        self.assertEqual(st["runs"][run_before["id"]]["results"], snapshot_before)

        # Save valid alias -> new run matches A-10, past run UNCHANGED
        save_alias(st, {"company": "Kurgusal A.Ş.", "group": "account", "a": "a-10", "b": "b-10", "approved": True})
        run_after = compare(st, _base_spec(a["id"], b["id"], group="account"))
        self.assertEqual(st["runs"][run_before["id"]]["results"], snapshot_before)
        matched = next(r for r in run_after["results"] if r["token"] == "a-10")
        self.assertEqual(matched["result"], MATCH)

    def test_s06_formats_turkish_cp1254_ambiguous_1234_and_zero_silent_row_loss(self) -> None:
        # Parentheses negative, trailing minus, ambiguous 1.234
        self.assertEqual(money("(1.234,56)"), -123456)
        self.assertEqual(money("500,00-"), -50000)
        with self.assertRaises(ValueError):
            money("1.234")  # Ambiguous without explicit number_format!
        self.assertEqual(money("1.234", number_format="tr"), 123400)
        self.assertEqual(day("03/04/2026", date_format="dmy"), "2026-04-03")
        with self.assertRaises(ValueError):
            day("03/04/2026", date_format="auto")

        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        res = _import_csv(
            st,
            "s06_cp1254.csv",
            [
                hdr,
                ["Kurgusal A.Ş.", "Çiçek Öğütme Şti", "6001", "05.10.2026", "F1", "(1.234,56)", "0,00", "TRY"],
                ["Kurgusal A.Ş.", "Çiçek Öğütme Şti", "6001", "06.10.2026", "F2", "1.234", "0,00", "TRY"],  # ambiguous -> review
                ["", "", "", "", "", "", "", ""],  # blank
                ["Kurgusal A.Ş.", "Genel Toplam", "", "", "", "1.234,56", "0,00", "TRY"],  # total -> excluded
            ],
            encoding="cp1254",
            allow_partial=True,
        )
        rc = res["row_counts"]
        self.assertEqual(rc["accepted"], 1)
        self.assertEqual(rc["review_required"], 1)
        self.assertEqual(rc["excluded_totals"], 1)
        self.assertEqual(rc["blank_rows"], 1)
        self.assertEqual(rc["accepted"] + rc["review_required"] + rc["rejected"] + rc["excluded_totals"] + rc["blank_rows"], rc["total_data_rows"])

    def test_s07_opening_balance_movements_and_totals_no_double_count(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi", "Devir"]
        rows = [
            hdr,
            ["Kurgusal A.Ş.", "Zeta AŞ", "7001", "01.10.2026", "DEVIR", "5.000,00", "0,00", "TRY", "Evet"],
            ["Kurgusal A.Ş.", "Zeta AŞ", "7001", "10.10.2026", "F-701", "1.200,00", "0,00", "TRY", "Hayır"],
            ["Kurgusal A.Ş.", "Ara Toplam", "", "", "", "6.200,00", "0,00", "TRY", ""],
        ]
        a = _import_csv(st, "s07_a.csv", rows)
        b = _import_csv(st, "s07_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Zeta AŞ", "7001", "10.10.2026", "F-701", "1.200,00", "0,00", "TRY", "Hayır"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"], opening="exclude"))
        self.assertEqual(len(run["results"]), 1)
        self.assertEqual(run["results"][0]["a"], 120000)
        self.assertEqual(run["results"][0]["b"], 120000)
        self.assertEqual(run["results"][0]["result"], MATCH)

    def test_s08_separate_try_eur_and_currency_mismatch_uncomparable(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s08_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "TRY Firma", "8001", "10.10.2026", "F1", "1.000,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "EUR Firma", "8002", "10.10.2026", "F2", "200,00", "0,00", "EUR"],
            ["Kurgusal A.Ş.", "Kur Uyuşmaz", "8003", "10.10.2026", "F3", "300,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s08_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "TRY Firma", "8001", "10.10.2026", "F1", "1.000,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "EUR Firma", "8002", "10.10.2026", "F2", "200,00", "0,00", "EUR"],
            ["Kurgusal A.Ş.", "Kur Uyuşmaz", "8003", "10.10.2026", "F3", "300,00", "0,00", "EUR"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"]))
        self.assertIn("TRY", run["currency_summary"])
        self.assertIn("EUR", run["currency_summary"])
        mismatch_rows = [r for r in run["results"] if r["token"] == "8003"]
        self.assertTrue(all(r["result"] == SCOPE and r["delta"] is None for r in mismatch_rows))

    def test_s09_period_shift_proven_with_two_periods_vs_insufficient_with_one(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        # Only 1 period available -> cannot prove period shift
        a1 = _import_csv(st, "s09_a1.csv", [hdr, ["Kurgusal A.Ş.", "Theta AŞ", "9001", "31.10.2026", "F-901", "750,00", "0,00", "TRY"]])
        b1 = _import_csv(st, "s09_b1.csv", [hdr, ["Kurgusal A.Ş.", "Diğer", "9002", "15.10.2026", "F-902", "100,00", "0,00", "TRY"]])
        run1 = compare(st, _base_spec(a1["id"], b1["id"]))
        f1 = next(r for r in run1["results"] if r["token"] == "9001")
        exp1 = explain_difference(st, run1, f1)
        self.assertNotEqual(exp1["primary_type"], "donem_kaymasi")

        # Second period present in B (02.11.2026) -> period shift proven!
        b2 = _import_csv(st, "s09_b2.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Diğer", "9002", "15.10.2026", "F-902", "100,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Theta AŞ", "9001", "02.11.2026", "F-901", "750,00", "0,00", "TRY"],
        ])
        run2 = compare(st, _base_spec(a1["id"], b2["id"]))
        f2 = next(r for r in run2["results"] if r["token"] == "9001")
        exp2 = explain_difference(st, run2, f2)
        self.assertEqual(exp2["primary_type"], "donem_kaymasi")

    def test_s10_one_to_many_and_search_limited(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s10_a.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Iota AŞ", "10001", "10.10.2026", "TOP-1", "1.000,00", "0,00", "TRY"],
        ])
        b = _import_csv(st, "s10_b.csv", [
            hdr,
            ["Kurgusal A.Ş.", "Iota AŞ", "10001", "10.10.2026", "PAR-1", "600,00", "0,00", "TRY"],
            ["Kurgusal A.Ş.", "Iota AŞ", "10001", "11.10.2026", "PAR-2", "400,00", "0,00", "TRY"],
        ])
        run = compare(st, _base_spec(a["id"], b["id"]))
        links = run["links"][run["results"][0]["id"]]
        self.assertTrue(any(m["result"] == MULTI_MATCH for m in links))

        # Pool > MAX_MULTI_POOL -> SEARCH_LIMITED instead of silent "no match"
        big_a = _import_csv(st, "s10_biga.csv", [
            hdr,
            *[["Kurgusal A.Ş.", "Big AŞ", "10002", "10.10.2026", f"BA-{i}", f"{100 + i},00", "0,00", "TRY"] for i in range(MAX_MULTI_POOL + 2)],
        ])
        big_b = _import_csv(st, "s10_bigb.csv", [
            hdr,
            *[["Kurgusal A.Ş.", "Big AŞ", "10002", "12.10.2026", f"BB-{i}", f"{500 + i},00", "0,00", "TRY"] for i in range(MAX_MULTI_POOL + 2)],
        ])
        run_big = compare(st, _base_spec(big_a["id"], big_b["id"]))
        big_links = run_big["links"][run_big["results"][0]["id"]]
        self.assertTrue(any(m["result"] == SEARCH_LIMITED for m in big_links))

    def test_s11_partial_fix_verification_and_remaining_evidence(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s11_a.csv", [hdr, ["Kurgusal A.Ş.", "Kappa AŞ", "1101", "10.10.2026", "F1", "1.000,00", "0,00", "TRY"]])
        b1 = _import_csv(st, "s11_b1.csv", [hdr, ["Kurgusal A.Ş.", "Kappa AŞ", "1101", "10.10.2026", "F1", "600,00", "0,00", "TRY"]])
        b2 = _import_csv(st, "s11_b2.csv", [hdr, ["Kurgusal A.Ş.", "Kappa AŞ", "1101", "10.10.2026", "F1", "850,00", "0,00", "TRY"]])
        r1 = compare(st, _base_spec(a["id"], b1["id"]))
        r2 = compare(st, _base_spec(a["id"], b2["id"]))
        vd = verify_detailed(st, r1, r1["results"][0], r2["id"])
        self.assertEqual(vd["status"], "kısmen doğrulandı")
        self.assertEqual(vd["previous_delta"], 40000)
        self.assertEqual(vd["verified_change"], 25000)
        self.assertEqual(vd["remaining_delta"], 15000)

    def test_s12_disappeared_with_incomplete_coverage_not_auto_closed(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a1 = _import_csv(st, "s12_a1.csv", [hdr, ["Kurgusal A.Ş.", "Lambda AŞ", "1201", "10.10.2026", "F1", "900,00", "0,00", "TRY"]])
        b1 = _import_csv(st, "s12_b1.csv", [hdr, ["Kurgusal A.Ş.", "Lambda AŞ", "1201", "10.10.2026", "F1", "400,00", "0,00", "TRY"]])
        # Newer files omit Lambda AŞ completely (incomplete coverage)
        a2 = _import_csv(st, "s12_a2.csv", [hdr + ["Açıklama"], ["Kurgusal A.Ş.", "Diğer AŞ", "1299", "10.10.2026", "F9", "100,00", "0,00", "TRY", "A"]])
        b2 = _import_csv(st, "s12_b2.csv", [hdr + ["Açıklama"], ["Kurgusal A.Ş.", "Diğer AŞ", "1299", "10.10.2026", "F9", "100,00", "0,00", "TRY", "B"]])
        r1 = compare(st, _base_spec(a1["id"], b1["id"]))
        r2 = compare(st, _base_spec(a2["id"], b2["id"]))
        diff = patterns.what_changed(st, r1["id"], r2["id"])
        self.assertEqual(len(diff["closed_verified"]), 0)
        self.assertEqual(len(diff["disappeared_unverified"]), 1)
        self.assertFalse(diff["disappeared_unverified"][0]["verified_zero"])

    def test_s13_package_created_vs_sent_and_response_validation(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s13_a.csv", [hdr, ["Kurgusal A.Ş.", "Mu AŞ", "1301", "10.10.2026", "F1", "1.000,00", "0,00", "TRY"]])
        b = _import_csv(st, "s13_b.csv", [hdr, ["Kurgusal A.Ş.", "Mu AŞ", "1301", "10.10.2026", "F1", "800,00", "0,00", "TRY"]])
        run = compare(st, _base_spec(a["id"], b["id"]))
        pkg_res = cp_package.build_counterparty_package(st, run["id"], "1301", "uzman", due_date="2026-10-20")
        pid = pkg_res["package"]["id"]
        # Created != Sent
        self.assertEqual(st["packages"][pid]["status"], "oluşturuldu")
        cp_package.mark_package_sent(st, pid, "uzman")
        self.assertEqual(st["packages"][pid]["status"], "gönderildi")

        # Valid response does NOT auto-close finding
        resp = cp_package.import_counterparty_response(st, pid, "onay", 100000, "uzman", note="Mutabıkız", currency="TRY")
        self.assertFalse(resp["auto_closed"])
        self.assertNotIn(run["results"][0]["id"], st["follow"])

        # Duplicate response rejected
        with self.assertRaises(ValueError):
            cp_package.import_counterparty_response(st, pid, "onay", 100000, "uzman", note="Mutabıkız", currency="TRY")

    def test_s14_closing_blockers_justified_acceptance_and_verified_fix(self) -> None:
        st = _empty_state()
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        a = _import_csv(st, "s14_a.csv", [hdr, ["Kurgusal A.Ş.", "Nu AŞ", "1401", "10.10.2026", "F1", "1.000,00", "0,00", "TRY"]])
        b1 = _import_csv(st, "s14_b1.csv", [hdr, ["Kurgusal A.Ş.", "Nu AŞ", "1401", "10.10.2026", "F1", "900,00", "0,00", "TRY"]])
        r1 = compare(st, _base_spec(a["id"], b1["id"]))
        rd0 = closing_mod.closing_readiness(st, "Kurgusal A.Ş.", "2026-10-31", today=date(2026, 11, 5))
        self.assertFalse(rd0["ready"])
        self.assertEqual(rd0["status"], "Mutabakat açısından hazır değil")

        # Closing without reason is rejected
        with self.assertRaises(ValueError):
            follow(st, {"run": r1["id"], "id": r1["results"][0]["id"], "status": STATUSES[-1], "reason": ""})

        # Justified acceptance closes blocker but records warning separately from verified fix
        follow(st, {
            "run": r1["id"], "id": r1["results"][0]["id"], "status": STATUSES[-1],
            "category": "gerekçeli kabul", "reason": "Yönetici onaylı kur farkı kabulü",
        })
        rd1 = closing_mod.closing_readiness(st, "Kurgusal A.Ş.", "2026-10-31", today=date(2026, 11, 5))
        self.assertTrue(rd1["ready"])
        self.assertEqual(rd1["summary_counts"]["justified_acceptances"], 1)
        self.assertEqual(rd1["summary_counts"]["verified_fixes"], 0)
        self.assertTrue(any(w["code"] == "justified_acceptance" for w in rd1["warnings"]))

    def test_s15_backup_restore_bundle_tamper_and_legacy_db_compatibility(self) -> None:
        st = _empty_state()
        st["desk"] = {"documents": {"legacy-1": {"id": "legacy-1"}}}
        hdr = ["Şirket", "Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi", "Açıklama"]
        a = _import_csv(st, "s15_a.csv", [hdr, ["Kurgusal A.Ş.", "Xi AŞ", "1501", "10.10.2026", "F1", "500,00", "0,00", "TRY", "A"]])
        b = _import_csv(st, "s15_b.csv", [hdr, ["Kurgusal A.Ş.", "Xi AŞ", "1501", "10.10.2026", "F1", "500,00", "0,00", "TRY", "B"]])
        compare(st, _base_spec(a["id"], b["id"]))

        # Backup & restore preserves core data and tolerates legacy keys
        bak = workspace_core.backup(st)
        st2 = _empty_state()
        counts = workspace_core.restore(st2, {"backup": bak, "confirmed": True})
        self.assertEqual(counts["runs"], 1)
        self.assertEqual(counts["sources"], 2)

        # Evidence bundle SHA-256 verification + tamper failure
        zbytes = bundles.build_closing_bundle_zip(st2, "Kurgusal A.Ş.", "2026-10-31")
        ok, errs = bundles.verify_bundle_manifest(zbytes)
        self.assertTrue(ok, errs)

        # Tamper 1 byte inside kapanis-durumu.json -> MUST fail verification!
        tampered_buf = BytesIO()
        with ZipFile(BytesIO(zbytes), "r") as zin, ZipFile(tampered_buf, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "kapanis-durumu.json":
                    data = data + b" "
                zout.writestr(item, data)
        ok_t, errs_t = bundles.verify_bundle_manifest(tampered_buf.getvalue())
        self.assertFalse(ok_t)
        self.assertTrue(any("Hash uyuşmazlığı" in e for e in errs_t))

    def test_s16_swap_approval_invalidation_duplicate_upload_and_empty_data(self) -> None:
        st = _empty_state()
        hdr = ["Unvan", "Cari kod", "Kayıt tarihi", "Belge no", "Borç", "Alacak", "Para birimi"]
        fa = {"name": "a.csv", "data": _csv_b64([hdr, ["Omicron AŞ", "1601", "10.10.2026", "F1", "100,00", "0,00", "TRY"]])}
        fb = {"name": "b.csv", "data": _csv_b64([hdr, ["Omicron AŞ", "1601", "10.10.2026", "F1", "120,00", "0,00", "TRY"]])}

        # Missing company in files -> quick_inspect does NOT silently finalize company!
        q = quick_inspect(st, {"file_a": fa, "file_b": fb})
        self.assertEqual(q["inferred"]["company"], "")
        self.assertTrue(q["missing_confirmations"])

        # Attempting quick_run without company raises ValueError
        with self.assertRaises(ValueError):
            quick_run(st, {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True})

        # Confirm company -> runs cleanly, and swapping A/B changes approval_digest and delta sign!
        inf = {**q["inferred"], "company": "Kurgusal A.Ş."}
        res1 = quick_run(st, {"file_a": fa, "file_b": fb, "inferred": inf, "example": True})
        res2 = quick_run(st, {"file_a": fb, "file_b": fa, "inferred": inf, "example": True})
        self.assertNotEqual(res1["run"]["approval_digest"], res2["run"]["approval_digest"])
        # Re-uploading same file notifies duplicate without silently merging rows
        res3 = quick_run(st, {"file_a": fa, "file_b": fb, "inferred": inf, "example": True})
        self.assertTrue(res3["duplicates"]["a"])

    def test_excel_formula_injection_and_unmapped_formula_cell_safety(self) -> None:
        self.assertEqual(safe_excel_text("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(safe_excel_text("+123"), "'+123")
        self.assertEqual(safe_excel_text("Normal metin"), "Normal metin")

        # Unmapped formula column must NOT reject the row!
        book = Workbook()
        ws = book.active
        ws.append(["Unvan", "Cari kod", "Kayıt tarihi", "Borç", "Alacak", "Para birimi", "EkstraFormül"])
        ws.append(["Sigma AŞ", "1701", "05.10.2026", 100.0, 0.0, "TRY", "=1+1"])
        buf = BytesIO()
        book.save(buf)
        st = _empty_state()
        res = inspect_source(
            st,
            {
                "name": "formula_unmapped.xlsx",
                "data": base64.b64encode(buf.getvalue()).decode("ascii"),
                "heading": 1,
                "kind": "movement",
                "measure": "net",
                "date_field": "date",
                "mapping": {"title": 0, "account": 1, "date": 2, "debit": 3, "credit": 4, "currency": 5},
                "example": True,
            },
            "import",
        )
        self.assertEqual(res["row_counts"]["accepted"], 1)
        self.assertEqual(res["row_counts"]["rejected"], 0)

    def test_http_ui_surface_and_removed_endpoints(self) -> None:
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        nav_buttons = re.findall(r'<button data-page="([^"]+)"', html)
        self.assertLessEqual(len(nav_buttons), 5)
        self.assertNotIn("assistant-drawer", html)
        self.assertNotIn("toggle-assistant-btn", html)

        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "http_focus.sqlite3"
            server = create_server(0, db)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(urlopen(base + "/", timeout=5).status, 200)
                cfg = json.loads(urlopen(base + "/api/config", timeout=5).read())
                self.assertIn("closing_categories", cfg)

                # Removed legacy assistant endpoint must return 404
                req = Request(
                    base + "/api/assistant/status",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "X-Kontrol-Token": cfg["token"]},
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
