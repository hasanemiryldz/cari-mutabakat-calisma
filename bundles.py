"""Bulk counterparty packages ZIP and Reconciliation Evidence Bundle ZIP with SHA-256 manifest."""

from __future__ import annotations

import base64
from io import BytesIO
import json
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile
import xlsxwriter

from closing import closing_readiness
from control import MATCH, SINGLE
from core.db import now
from core.parsing import fingerprint, normalized, safe_excel_text
from core.workspace_core import verify_audit_log
from package import build_counterparty_package

INTEGRITY_NOTE = (
    "Hukuki imza değildir, bütünlük özetidir. Yerel veritabanını yöneten kişi tüm zinciri yeniden oluşturabilir. "
    "Çıktılar resmî muhasebe fişi veya ERP aktarım dosyası değildir."
)


def _write_manifest(archive: ZipFile, entries: list[tuple[str, bytes]], kind: str) -> None:
    manifest = {
        "kind": kind,
        "generated_at": now(),
        "note": INTEGRITY_NOTE,
        "files": {path: fingerprint(data) for path, data in sorted(entries)},
    }
    archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))


def verify_bundle_manifest(zip_bytes: bytes) -> tuple[bool, list[str]]:
    """Independently verify every file inside a ZIP against its manifest.json SHA-256."""
    errors: list[str] = []
    with ZipFile(BytesIO(zip_bytes), "r") as zf:
        if "manifest.json" not in zf.namelist():
            return False, ["manifest.json eksik."]
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        files = manifest.get("files") or {}
        for path, expected_hash in files.items():
            if path not in zf.namelist():
                errors.append(f"Eksik dosya: {path}")
                continue
            actual = fingerprint(zf.read(path))
            if actual != expected_hash:
                errors.append(f"Hash uyuşmazlığı: {path}")
    return len(errors) == 0, errors


def build_bulk_packages_zip(state: dict[str, Any], run_id: str, actor: str) -> bytes:
    """Build single ZIP with per-counterparty packages + index.xlsx + SHA-256 manifest (no auto-send)."""
    run = state["runs"].get(run_id)
    if not run:
        raise ValueError("Çalıştırma bulunamadı.")
    open_tokens = sorted({r["token"] for r in run["results"] if r["result"] not in (MATCH, SINGLE)})
    entries: list[tuple[str, bytes]] = []
    index_rows: list[tuple[str, str, str, int]] = []

    for tok in open_tokens:
        pkg = build_counterparty_package(state, run_id, tok, actor=actor)
        safe = "".join(ch if ch.isalnum() else "_" for ch in tok)[:32] or "cari"
        entries.append((f"paketler/{safe}/mutabakat.xlsx", pkg["xlsx"]))
        entries.append((f"paketler/{safe}/mektup.html", pkg["html"].encode("utf-8")))
        entries.append((f"paketler/{safe}/taslak.eml", pkg["eml"]))
        index_rows.append((tok, pkg["package"]["title"], pkg["package"]["currency"], pkg["package"]["expected_delta_kurus"]))

    idx_buf = BytesIO()
    with xlsxwriter.Workbook(idx_buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Index")
        ws.write_row(0, 0, ["Cari kodu", "Unvan", "Para birimi", "Fark"])
        for i, row in enumerate(index_rows, 1):
            ws.write_string(i, 0, safe_excel_text(row[0]))
            ws.write_string(i, 1, safe_excel_text(row[1]))
            ws.write_string(i, 2, safe_excel_text(row[2]))
            ws.write_number(i, 3, row[3] / 100)
    entries.append(("index.xlsx", idx_buf.getvalue()))

    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        for path, data in entries:
            archive.writestr(path, data)
        _write_manifest(archive, entries, "toplu-karsi-taraf-paketi")
    return out.getvalue()


def build_closing_bundle_zip(state: dict[str, Any], company: str, period_end: str, chain_head: str = "") -> bytes:
    """Build Reconciliation Evidence Bundle ZIP linking sources, approved scope, results, follow-ups, attachments, and SHA-256 manifest."""
    readiness = closing_readiness(state, company, period_end)
    comp_norm = normalized(company)
    matching_runs = [
        r for r in state.get("runs", {}).values()
        if normalized(r["spec"]["company"]) == comp_norm and r["spec"]["end"] == period_end
    ]
    latest_run = matching_runs[-1] if matching_runs else None

    xl_buf = BytesIO()
    with xlsxwriter.Workbook(xl_buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Kapanış Özeti")
        num = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00)"})
        ws.write_string(0, 0, INTEGRITY_NOTE)
        ws.write_row(2, 0, ["Şirket", safe_excel_text(company), "Dönem", safe_excel_text(period_end), "Durum", safe_excel_text(readiness["status"])])
        ws.write_row(4, 0, ["Önem", "Kod", "Açıklama"])
        for idx, item in enumerate(readiness["blockers"] + readiness["warnings"], 5):
            ws.write_row(idx, 0, [safe_excel_text(item["severity"]), safe_excel_text(item["code"]), safe_excel_text(item["detail"])])
        if latest_run:
            ws2 = book.add_worksheet("Mutabakat Sonuçları")
            ws2.write_row(0, 0, ["Cari", "Unvan", "Dönem", "PB", "A", "B", "Fark", "Sonuç", "Takip"])
            follow_map = state.get("follow") or {}
            for i, r in enumerate(latest_run["results"], 1):
                ws2.write_string(i, 0, safe_excel_text(r["token"]))
                ws2.write_string(i, 1, safe_excel_text(r["title"]))
                ws2.write_string(i, 2, safe_excel_text(r["period"]))
                ws2.write_string(i, 3, safe_excel_text(r["currency"]))
                if r.get("a") is not None:
                    ws2.write_number(i, 4, r["a"] / 100, num)
                if r.get("b") is not None:
                    ws2.write_number(i, 5, r["b"] / 100, num)
                if r.get("delta") is not None:
                    ws2.write_number(i, 6, r["delta"] / 100, num)
                ws2.write_string(i, 7, safe_excel_text(r["result"]))
                ws2.write_string(i, 8, safe_excel_text(follow_map.get(r["id"], {}).get("status", "—")))

    source_inventory = []
    scope_snapshot = {}
    findings_payload = []
    entries: list[tuple[str, bytes]] = []

    if latest_run:
        for role in ("a", "b"):
            sid = latest_run.get(role)
            src = (state.get("sources") or {}).get(sid) if sid else None
            if src:
                source_inventory.append({
                    "role": role.upper(),
                    "id": src["id"],
                    "name": src["name"],
                    "sheet": src["sheet"],
                    "digest": src["digest"],
                    "valid_rows": len(src.get("rows", [])),
                    "issues": len(src.get("issues", [])),
                    "mapping": src.get("mapping", {}),
                    "format_options": src.get("format_options", {}),
                })
        scope_snapshot = {
            "run_id": latest_run["id"],
            "at": latest_run["at"],
            "approval_digest": latest_run.get("approval_digest", ""),
            "spec": latest_run["spec"],
            "aliases": latest_run.get("aliases", {}),
            "alias_versions": latest_run.get("alias_versions", []),
            "currency_summary": latest_run.get("currency_summary", {}),
        }
        follow_map = state.get("follow") or {}
        ev_store = state.get("evidence") or {}
        seen_ev: set[str] = set()
        for r in latest_run["results"]:
            trk = follow_map.get(r["id"], {})
            findings_payload.append({"result": r, "tracking": trk})
            for eid in trk.get("evidence") or []:
                if eid in ev_store and eid not in seen_ev:
                    seen_ev.add(eid)
                    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in ev_store[eid]["name"])[:80]
                    entries.append((f"ekler/{eid[:8]}-{safe_name}", base64.b64decode(ev_store[eid]["data"])))

    audit_info = verify_audit_log(state)
    entries.extend([
        ("kapanis-ozeti.xlsx", xl_buf.getvalue()),
        ("kapanis-durumu.json", json.dumps(readiness, ensure_ascii=False, indent=2).encode("utf-8")),
        ("kaynak-envanteri.json", json.dumps(source_inventory, ensure_ascii=False, indent=2).encode("utf-8")),
        ("onayli-kapsam.json", json.dumps(scope_snapshot, ensure_ascii=False, indent=2).encode("utf-8")),
        ("bulgular-ve-takip.json", json.dumps(findings_payload, ensure_ascii=False, indent=2).encode("utf-8")),
        ("denetim-zinciri.json", json.dumps({
            "db_head_hash": chain_head,
            "audit_log_check": audit_info,
            "audit_events": (state.get("audit_log") or [])[-200:],
            "note": INTEGRITY_NOTE,
        }, ensure_ascii=False, indent=2).encode("utf-8")),
    ])

    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        for path, data in entries:
            archive.writestr(path, data)
        _write_manifest(archive, entries, "donem-kapanis-dosyasi")
    return out.getvalue()
