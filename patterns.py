"""Period-over-period 'What changed?' comparison (no autonomous rule learning)."""

from __future__ import annotations

from io import BytesIO
from typing import Any
import xlsxwriter

from control import MATCH, QUALITY, SCOPE, SINGLE
from core.parsing import safe_excel_text


def what_changed(state: dict[str, Any], old_run_id: str, new_run_id: str) -> dict[str, Any]:
    """Compare two runs into explicit categories; never treat disappeared rows with missing coverage as 'closed_verified'."""
    old_run = state["runs"][old_run_id]
    new_run = state["runs"][new_run_id]
    old_open = {(r["token"], r["currency"]): r for r in old_run["results"] if r["result"] not in (MATCH, SINGLE)}
    new_all = {(r["token"], r["currency"]): r for r in new_run["results"]}
    new_open = {k: r for k, r in new_all.items() if r["result"] not in (MATCH, SINGLE)}

    scope_compatible = (
        old_run["lineage"] == new_run["lineage"]
        and old_run.get("aliases") == new_run.get("aliases")
    )

    buckets: dict[str, list[dict[str, Any]]] = {
        "new": [],
        "closed_verified": [],
        "disappeared_unverified": [],
        "worsened": [],
        "improved": [],
        "unchanged_aging": [],
        "uncomparable": [],
    }

    for pair in sorted(set(old_open) | set(new_open)):
        prev, cur = old_open.get(pair), new_open.get(pair)
        if cur is not None and cur["result"] in (SCOPE, QUALITY):
            buckets["uncomparable"].append({
                "token": cur["token"],
                "currency": cur["currency"],
                "old_delta": prev["delta"] if prev else None,
                "new_delta": cur.get("delta"),
                "note": cur.get("reason") or cur["result"],
            })
        elif prev is None and cur is not None:
            buckets["new"].append({
                "token": cur["token"],
                "currency": cur["currency"],
                "new_delta": cur["delta"],
            })
        elif prev is not None and cur is None:
            matched = new_all.get(pair)
            if scope_compatible and matched and matched["result"] == MATCH and matched["delta"] == 0:
                buckets["closed_verified"].append({
                    "token": prev["token"],
                    "currency": prev["currency"],
                    "old_delta": prev["delta"],
                    "verified_zero": True,
                })
            else:
                buckets["disappeared_unverified"].append({
                    "token": prev["token"],
                    "currency": prev["currency"],
                    "old_delta": prev["delta"],
                    "verified_zero": False,
                    "note": "Yeni dosyada görünmüyor ancak sıfır farkla doğrulanmadı (eksik kapsam olabilir); otomatik kapatılmadı.",
                })
        elif prev is not None and cur is not None:
            p_abs, c_abs = abs(prev["delta"] or 0), abs(cur["delta"] or 0)
            entry = {
                "token": cur["token"],
                "currency": cur["currency"],
                "old_delta": prev["delta"],
                "new_delta": cur["delta"],
            }
            if c_abs > p_abs:
                buckets["worsened"].append(entry)
            elif c_abs < p_abs:
                buckets["improved"].append(entry)
            else:
                buckets["unchanged_aging"].append(entry)

    total = sum(len(v) for v in buckets.values())
    return {
        "old_run_id": old_run_id,
        "new_run_id": new_run_id,
        "scope_compatible": scope_compatible,
        "total_findings": total,
        **buckets,
    }


def export_what_changed_xlsx(diff: dict[str, Any]) -> bytes:
    """Export 'Ne değişti?' comparison to XLSX with formula-injection protection."""
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Ne Değişti")
        ws.write_row(0, 0, ["Sınıf", "Cari", "Para birimi", "Önceki fark", "Yeni fark", "Not"])
        row_idx = 1
        labels = [
            ("new", "Yeni"),
            ("closed_verified", "Kapanan (veride doğrulandı)"),
            ("disappeared_unverified", "Artık görünmeyen (doğrulanmadı)"),
            ("worsened", "Kötüleşen"),
            ("improved", "Kısmen azalan"),
            ("unchanged_aging", "Devam eden / değişmeyen"),
            ("uncomparable", "Karşılaştırılamayan"),
        ]
        for key_name, label in labels:
            for item in diff.get(key_name, []):
                ws.write_string(row_idx, 0, label)
                ws.write_string(row_idx, 1, safe_excel_text(item["token"]))
                ws.write_string(row_idx, 2, safe_excel_text(item["currency"]))
                if item.get("old_delta") is not None:
                    ws.write_number(row_idx, 3, item["old_delta"] / 100)
                if item.get("new_delta") is not None:
                    ws.write_number(row_idx, 4, item["new_delta"] / 100)
                ws.write_string(row_idx, 5, safe_excel_text(item.get("note", "")))
                row_idx += 1
    return buf.getvalue()
