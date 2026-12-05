"""Faz 2: Formula-aware intake analysis, grouped issue report, bulk fix preview/apply, and XLSX export."""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from typing import Any
import xlsxwriter

from core.db import key, now
from intake.cleaners import (
    canonical_title,
    parse_dirty_date,
    parse_dirty_money,
    validate_tckn,
    validate_vkn,
)

MONEY_FIELDS = {"debit", "credit", "amount", "balance"}
DATE_FIELDS = {"date", "doc_date"}


def _process_cell(
    field: str,
    val: Any,
    profile: str | None,
    allow_2y: bool,
) -> tuple[Any, list[str], list[str]]:
    warnings: list[str] = []
    if field in MONEY_FIELDS:
        parsed, tags = parse_dirty_money(val, profile=profile)
        return parsed, tags, warnings
    if field in DATE_FIELDS:
        parsed_d, tags = parse_dirty_date(val, allow_two_digit_year=allow_2y)
        return parsed_d, tags, warnings
    text = str(val).strip()
    if field == "tax_id":
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) == 10 and not validate_vkn(digits):
            warnings.append("VKN sağlama uyarısı")
        elif len(digits) == 11 and not validate_tckn(digits):
            warnings.append("TCKN sağlama uyarısı")
    return text, [], warnings


def analyze_intake(
    rows: list[dict[str, Any]],
    mapping: dict[str, int],
    *,
    profile: str | None = None,
    allow_2y: bool = False,
    accept_formula_cache: bool = False,
) -> dict[str, Any]:
    """Analyze rows with mapped-column formula checks, grouped issues, and exact counts."""
    accepted: list[dict[str, Any]] = []
    warned: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in rows:
        num = int(row["number"])
        cells = row["cells"]
        formula_cols: set[int] = set(row.get("formula_cols") or [])
        mapped_formulas = formula_cols & set(mapping.values())
        row_warns: list[str] = []
        row_fixes: list[dict[str, Any]] = []
        values: dict[str, Any] = {}
        try:
            if mapped_formulas and not accept_formula_cache:
                raise ValueError("Eşlenen sütunda formül bulundu.")
            if mapped_formulas and accept_formula_cache:
                row_warns.append("formül değeri kullanıldı")
            for field, col_idx in mapping.items():
                val = cells[col_idx] if col_idx < len(cells) else None
                if val is None or str(val).strip() == "":
                    continue
                parsed, tags, w_list = _process_cell(field, val, profile, allow_2y)
                values[field] = parsed
                row_warns.extend(w_list)
                if tags:
                    row_fixes.append({"row": num, "field": field, "before": str(val), "after": parsed, "tags": tags})
            if "title" in values:
                values["canonical_title"] = canonical_title(values["title"])
            entry = {"number": num, "values": values, "warnings": row_warns, "fixes": row_fixes, "raw": cells}
            if row_warns:
                warned.append(entry)
            else:
                accepted.append(entry)
        except ValueError as exc:
            err = str(exc)
            item = {"number": num, "error": err, "raw": cells}
            rejected.append(item)
            groups[err].append(item)

    grouped = [
        {"reason": r, "count": len(items), "sample_row": items[0]["number"], "suggestion": "Profil seçin veya kaynağı düzeltin."}
        for r, items in sorted(groups.items(), key=lambda kv: -len(kv[1]))
    ]
    return {
        "total": len(rows),
        "accepted": accepted,
        "warned": warned,
        "rejected": rejected,
        "grouped_issues": grouped,
    }


def preview_bulk_fix(
    rows: list[dict[str, Any]],
    mapping: dict[str, int],
    *,
    profile: str | None = None,
    allow_2y: bool = False,
    accept_formula_cache: bool = False,
) -> dict[str, Any]:
    """Read-only preview of every cell that bulk remediation would normalize."""
    analysis = analyze_intake(
        rows, mapping, profile=profile, allow_2y=allow_2y, accept_formula_cache=accept_formula_cache
    )
    changes: list[dict[str, Any]] = []
    for entry in analysis["accepted"] + analysis["warned"]:
        changes.extend(entry["fixes"])
    return {
        "changes": changes,
        "change_count": len(changes),
        "remaining_issues": analysis["rejected"],
        "analysis": analysis,
    }


def apply_bulk_fix(
    state: dict[str, Any],
    source_id: str,
    rows: list[dict[str, Any]],
    mapping: dict[str, int],
    actor: str,
    *,
    profile: str | None = None,
    allow_2y: bool = False,
    accept_formula_cache: bool = False,
) -> dict[str, Any]:
    """Create a NEW cleaned source copy without ever mutating the original source; log cell events."""
    prev = preview_bulk_fix(
        rows, mapping, profile=profile, allow_2y=allow_2y, accept_formula_cache=accept_formula_cache
    )
    new_id = key([source_id, "cleaned", now(), prev["change_count"]])
    cleaned_rows = prev["analysis"]["accepted"] + prev["analysis"]["warned"]
    state.setdefault("cleaned_sources", {})[new_id] = {
        "id": new_id,
        "origin_source_id": source_id,
        "at": now(),
        "actor": actor,
        "rows": cleaned_rows,
        "remaining_issues": prev["remaining_issues"],
    }
    audit = state.setdefault("intake_audit", [])
    for ch in prev["changes"]:
        audit.append({"at": now(), "actor": actor, "source_id": new_id, **ch})
    return {
        "cleaned_source_id": new_id,
        "origin_source_id": source_id,
        "applied_changes": prev["changes"],
        "remaining_issues": prev["remaining_issues"],
    }


def export_remediation_xlsx(cleaned_rows: list[dict[str, Any]], remaining_issues: list[dict[str, Any]]) -> bytes:
    """Export cleaned rows and remaining issues as a two-sheet XLSX workbook."""
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws_ok = book.add_worksheet("Temizlenmiş Satırlar")
        ws_err = book.add_worksheet("Kalan Sorunlar")
        ws_ok.write_row(0, 0, ["Satır", "Değerler", "Uyarılar"])
        for idx, r in enumerate(cleaned_rows, 1):
            ws_ok.write_number(idx, 0, r["number"])
            ws_ok.write_string(idx, 1, str(r["values"])[:32000])
            ws_ok.write_string(idx, 2, "; ".join(r.get("warnings", [])))
        ws_err.write_row(0, 0, ["Satır", "Sorun"])
        for idx, e in enumerate(remaining_issues, 1):
            ws_err.write_number(idx, 0, e["number"])
            ws_err.write_string(idx, 1, str(e["error"]))
    return buf.getvalue()
