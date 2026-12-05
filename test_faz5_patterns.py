"""Faz 5 tests: recurring pattern detection (2,3,4 periods), read-only preview, rule versioning, what-changed."""

from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import unittest

from openpyxl import load_workbook

from control import compare
from patterns import (
    active_rule_versions,
    approve_rule,
    detect_recurring_patterns,
    disable_rule,
    export_what_changed_xlsx,
    preview_rule_impact,
    what_changed,
)
from sources import inspect as inspect_source
from tracking import verify

MAP = {"title": 0, "account": 1, "date": 2, "document": 3, "debit": 4, "credit": 5, "currency": 6}


def _mk_csv(name: str, rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": name, "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class Faz5PatternTests(unittest.TestCase):
    def test_recurring_patterns_preview_versioning_and_disable(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        months = [("2026-07-01", "2026-07-31", "30.07.2026", "02.08.2026"),
                  ("2026-08-01", "2026-08-31", "30.08.2026", "02.09.2026"),
                  ("2026-09-01", "2026-09-30", "29.09.2026", "02.10.2026")]
        run_ids = []
        for idx, (s_d, e_d, da, db) in enumerate(months, 1):
            sa = inspect_source(state, _mk_csv(f"a{idx}.csv", [["Alfa", "01", da, f"F{idx}", "500,00", "0", "TRY"]]), "import")["id"]
            sb = inspect_source(state, _mk_csv(f"b{idx}.csv", [["Alfa", "01", db, f"F{idx}", "500,00", "0", "TRY"]]), "import")["id"]
            r = compare(state, {
                "company": "Demo", "a": sa, "b": sb, "start": s_d, "end": e_d,
                "a_start": s_d, "a_end": e_d, "b_start": s_d, "b_end": e_d,
                "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
            })
            run_ids.append(r["id"])

        props3 = detect_recurring_patterns(state, "Demo", min_consecutive=3)
        self.assertEqual(len(props3), 1)
        self.assertEqual(props3[0]["rule_type"], "shift_window")
        self.assertEqual(len(detect_recurring_patterns(state, "Demo", min_consecutive=4)), 0)

        # Preview must NOT mutate state
        snap = deepcopy(state)
        prev = preview_rule_impact(state, props3[0])
        self.assertEqual(prev["affected_results"], 3)
        self.assertEqual(state, snap)

        # Tolerance rule MUST be rejected (Rule 7)
        with self.assertRaises(ValueError):
            approve_rule(state, {"id": "x", "company": "Demo", "rule_type": "tolerance", "token": "01"}, actor="hasan")

        # Approve, check version, verify past run unchanged, disable reverts
        rule = approve_rule(state, props3[0], actor="hasan")
        self.assertEqual(active_rule_versions(state, "Demo"), [1])
        self.assertNotIn("rule_versions", state["runs"][run_ids[0]])
        disable_rule(state, rule["id"], actor="hasan")
        self.assertEqual(active_rule_versions(state, "Demo"), [])

    def test_what_changed_exhaustive_and_verify_rule_version_check(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        sa1 = inspect_source(state, _mk_csv("a1.csv", [
            ["C1", "01", "10.10.2026", "F1", "100,00", "0", "TRY"],  # will close
            ["C2", "02", "10.10.2026", "F2", "200,00", "0", "TRY"],  # will worsen
            ["C3", "03", "10.10.2026", "F3", "300,00", "0", "TRY"],  # will improve
            ["C4", "04", "10.10.2026", "F4", "400,00", "0", "TRY"],  # unchanged
        ]), "import")["id"]
        sb1 = inspect_source(state, _mk_csv("b1.csv", [["C9", "99", "10.10.2026", "F9", "10,00", "0", "TRY"]]), "import")["id"]
        r1 = compare(state, {
            "company": "Demo", "a": sa1, "b": sb1, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })

        sa2 = inspect_source(state, _mk_csv("a2.csv", [
            ["C1", "01", "10.10.2026", "F1", "100,00", "0", "TRY"],
            ["C2", "02", "10.10.2026", "F2", "500,00", "0", "TRY"],
            ["C3", "03", "10.10.2026", "F3", "100,00", "0", "TRY"],
            ["C4", "04", "10.10.2026", "F4", "400,00", "0", "TRY"],
            ["C5", "05", "10.10.2026", "F5", "250,00", "0", "TRY"],  # new
        ]), "import")["id"]
        sb2 = inspect_source(state, _mk_csv("b2.csv", [
            ["C1", "01", "10.10.2026", "F1", "100,00", "0", "TRY"],
            ["C9", "99", "10.10.2026", "F9", "10,00", "0", "TRY"],
        ]), "import")["id"]
        r2 = compare(state, {
            "company": "Demo", "a": sa2, "b": sb2, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })
        diff = what_changed(state, r1["id"], r2["id"])
        self.assertEqual(len(diff["new"]), 1)
        self.assertEqual(len(diff["closed_verified"]), 1)
        self.assertEqual(len(diff["worsened"]), 1)
        self.assertEqual(len(diff["improved"]), 1)
        self.assertEqual(len(diff["unchanged_aging"]), 2)  # C4 + C9
        self.assertEqual(diff["total_findings"], 6)
        wb = load_workbook(BytesIO(export_what_changed_xlsx(diff)))
        self.assertIn("Ne Değişti", wb.sheetnames)

        # tracking.verify detects rule_versions mismatch
        r2["rule_versions"] = [1]
        c1_row = next(x for x in r1["results"] if x["token"] == "01")
        self.assertIn("değişti", verify(state, r1, c1_row, r2["id"]))


if __name__ == "__main__":
    unittest.main()
