"""Counterparty reconciliation package (XLSX + printable HTML + .eml draft) and response import."""

from __future__ import annotations

from email.message import EmailMessage
import html
from io import BytesIO
from typing import Any
import xlsxwriter

from core.db import key, now
from core.parsing import normalized, safe_excel_text
from core.workspace_core import log_audit_event


def _fmt_kurus(value: int | None, currency: str) -> str:
    if value is None:
        return "—"
    sign = "-" if value < 0 else ""
    whole, cents = divmod(abs(value), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{cents:02d} {currency}"


def _finding_snapshot_digest(findings: list[dict[str, Any]]) -> str:
    core = [
        (f["token"], f["period"], f["currency"], f.get("a"), f.get("b"), f.get("delta"), f["result"])
        for f in sorted(findings, key=lambda x: (x["currency"], x["period"]))
    ]
    return key(core)


def _build_package_xlsx(company: str, title: str, token: str, findings: list[dict[str, Any]]) -> bytes:
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Mutabakat Paketi")
        head = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF"})
        num = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00)"})
        ws.write_string(0, 0, safe_excel_text(f"{company} — Cari Mutabakat Fark Listesi (Resmî fiş değildir)"))
        ws.write_string(1, 0, safe_excel_text(f"Karşı Taraf: {title} ({token})"))
        ws.write_row(3, 0, ["Dönem", "Para birimi", "A Tutarı", "B Tutarı", "Fark (A - B)", "Sonuç", "Bulgu ID"], head)
        for idx, f in enumerate(findings, 4):
            ws.write_string(idx, 0, safe_excel_text(f["period"]))
            ws.write_string(idx, 1, safe_excel_text(f["currency"]))
            if f.get("a") is not None:
                ws.write_number(idx, 2, f["a"] / 100, num)
            if f.get("b") is not None:
                ws.write_number(idx, 3, f["b"] / 100, num)
            if f.get("delta") is not None:
                ws.write_number(idx, 4, f["delta"] / 100, num)
            ws.write_string(idx, 5, safe_excel_text(f["result"]))
            ws.write_string(idx, 6, safe_excel_text(f["id"]))
        sig_row = 4 + len(findings) + 2
        ws.write_row(sig_row, 0, ["Hazırlayan", "Kontrol Eden", "Karşı Taraf Onay / İmza"], head)
    return buf.getvalue()


def _build_package_html(company: str, title: str, token: str, findings: list[dict[str, Any]]) -> str:
    rows_html = "".join(
        f"<tr><td>{html.escape(f['period'])}</td><td>{html.escape(f['currency'])}</td>"
        f"<td>{html.escape(_fmt_kurus(f.get('a'), f['currency']))}</td>"
        f"<td>{html.escape(_fmt_kurus(f.get('b'), f['currency']))}</td>"
        f"<td>{html.escape(_fmt_kurus(f.get('delta'), f['currency']))}</td>"
        f"<td>{html.escape(f['result'])}</td></tr>"
        for f in findings
    )
    return (
        f"<!doctype html><html lang='tr'><head><meta charset='utf-8'><title>Mutabakat Paylaşım Paketi</title></head>"
        f"<body><h1>{html.escape(company)} — Cari Hesap Mutabakat Özeti</h1>"
        f"<p>Sayın <strong>{html.escape(title)}</strong> ({html.escape(token)}), aşağıdaki farkların kontrolünü rica ederiz.</p>"
        f"<table border='1' cellpadding='6'><thead><tr><th>Dönem</th><th>PB</th><th>A</th><th>B</th><th>Fark</th><th>Durum</th></tr></thead>"
        f"<tbody>{rows_html}</tbody></table>"
        f"<p><em>Taslak paylaşım çıktısıdır; otomatik gönderim yapılmaz, gönderim öncesi kullanıcı kontrolü gerekir.</em></p></body></html>"
    )


def _build_eml_draft(company: str, title: str, recipient_email: str, xlsx_bytes: bytes, findings: list[dict[str, Any]]) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = f"Cari Hesap Mutabakat Talebi — {company} / {title}"
    msg["From"] = "muhasebe@yerel.invalid"
    msg["To"] = recipient_email or "karsi-taraf@yerel.invalid"
    summary_lines = [
        f"- {f['period']} ({f['currency']}): A={_fmt_kurus(f.get('a'), f['currency'])}, "
        f"B={_fmt_kurus(f.get('b'), f['currency'])}, Fark={_fmt_kurus(f.get('delta'), f['currency'])}"
        for f in findings
    ]
    msg.set_content(
        f"Sayın {title} Muhasebe Yetkilisi,\n\n"
        f"{company} cari hesap mutabakat özeti ektedir:\n" + "\n".join(summary_lines) + "\n\n"
        "Onay veya itirazınızı ekteki dosya üzerinden paylaşmanızı rica ederiz.\n"
    )
    msg.add_attachment(
        xlsx_bytes,
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="mutabakat-paketi.xlsx",
    )
    return msg.as_bytes()


def build_counterparty_package(
    state: dict[str, Any],
    run_id: str,
    token: str,
    actor: str,
    *,
    recipient_email: str = "",
    due_date: str = "",
) -> dict[str, Any]:
    """Generate XLSX + printable HTML + .eml draft for ONLY the selected counterparty; status starts as 'oluşturuldu'."""
    run = state["runs"].get(run_id)
    if not run:
        raise ValueError("Çalıştırma bulunamadı.")
    tok_norm = normalized(token)
    findings = [r for r in run["results"] if normalized(r["token"]) == tok_norm]
    if not findings:
        raise ValueError("Bu cari için çalıştırma sonucu bulunamadı.")
    company = run["spec"]["company"]
    title = findings[0]["title"]
    xlsx_bytes = _build_package_xlsx(company, title, findings[0]["token"], findings)
    html_text = _build_package_html(company, title, findings[0]["token"], findings)
    eml_bytes = _build_eml_draft(company, title, recipient_email, xlsx_bytes, findings)
    digest = _finding_snapshot_digest(findings)

    pkg_id = key([run_id, tok_norm, digest, len(state.get("packages") or {})])
    ts = now()
    record = {
        "id": pkg_id,
        "run_id": run_id,
        "approval_digest": run.get("approval_digest", ""),
        "alias_versions": list(run.get("alias_versions") or []),
        "finding_ids": [f["id"] for f in findings],
        "company": company,
        "token": findings[0]["token"],
        "title": title,
        "currency": findings[0]["currency"],
        "expected_amount_kurus": findings[0].get("a") or 0,
        "expected_delta_kurus": findings[0].get("delta") or 0,
        "data_digest": digest,
        "created_at": ts,
        "sent_at": "",
        "last_activity_at": ts,
        "due_date": due_date,
        "status": "oluşturuldu",
        "responses": [],
    }
    state.setdefault("packages", {})[pkg_id] = record
    state.setdefault("package_events", []).append({
        "at": ts, "actor": actor, "package_id": pkg_id, "action": "oluşturuldu", "digest": digest,
    })
    log_audit_event(state, actor, "package", pkg_id, "oluşturuldu", version=run_id[:8], detail=f"{title} ({findings[0]['token']})")
    return {"package": record, "xlsx": xlsx_bytes, "eml": eml_bytes, "html": html_text}


def mark_package_sent(state: dict[str, Any], package_id: str, actor: str) -> dict[str, Any]:
    """Explicit user action marking a created package as sent (no automatic sending)."""
    pkg = (state.get("packages") or {}).get(package_id)
    if not pkg:
        raise ValueError("Mutabakat paketi bulunamadı.")
    ts = now()
    pkg["status"] = "gönderildi"
    pkg["sent_at"] = ts
    pkg["last_activity_at"] = ts
    state.setdefault("package_events", []).append({
        "at": ts, "actor": actor, "package_id": package_id, "action": "gönderildi", "digest": pkg["data_digest"],
    })
    log_audit_event(state, actor, "package", package_id, "gönderildi", detail=f"{pkg['title']} ({pkg['token']})")
    return pkg


def import_counterparty_response(
    state: dict[str, Any],
    package_id: str,
    decision: str,
    reported_amount_kurus: int,
    actor: str,
    *,
    note: str = "",
    currency: str = "",
) -> dict[str, Any]:
    """Import counterparty approval/dispute response; never auto-closes findings."""
    if decision not in ("onay", "itiraz"):
        raise ValueError("Yanıt kararı 'onay' veya 'itiraz' olmalıdır.")
    pkg = (state.get("packages") or {}).get(package_id)
    if not pkg:
        raise ValueError("Mutabakat paketi bulunamadı.")
    if currency and currency.strip().upper() != pkg["currency"]:
        raise ValueError(f"Yanıt para birimi ({currency}) paket para birimiyle ({pkg['currency']}) uyuşmuyor.")

    resp_digest = key([package_id, decision, int(reported_amount_kurus), note.strip()])
    if any(r["digest"] == resp_digest for r in pkg["responses"]):
        raise ValueError("Aynı karşı taraf yanıtı iki kez içe alınamaz.")

    run = state["runs"].get(pkg["run_id"])
    cur_findings = [r for r in (run["results"] if run else []) if r["token"] == pkg["token"]]
    cur_digest = _finding_snapshot_digest(cur_findings)
    # Also check if a newer run exists for the same lineage with different figures
    stale_warning = ""
    if cur_digest != pkg["data_digest"]:
        stale_warning = "Gönderilen veriyle güncel veri farklı"
    elif run:
        newer = [
            r for r in state.get("runs", {}).values()
            if r["id"] != run["id"] and r["lineage"] == run["lineage"] and r["at"] > run["at"]
        ]
        if newer:
            latest_f = [x for x in newer[-1]["results"] if x["token"] == pkg["token"]]
            if _finding_snapshot_digest(latest_f) != pkg["data_digest"]:
                stale_warning = "Paket eski çalıştırmaya ait; daha yeni veride tutar değişmiş"

    mismatch = int(reported_amount_kurus) != int(pkg["expected_amount_kurus"])
    ts = now()
    entry = {
        "digest": resp_digest,
        "at": ts,
        "actor": actor,
        "decision": decision,
        "reported_amount_kurus": int(reported_amount_kurus),
        "currency": pkg["currency"],
        "amount_mismatch": mismatch,
        "data_changed_warning": stale_warning,
        "note": note.strip(),
        "auto_closed": False,
    }
    pkg["responses"].append(entry)
    pkg["status"] = "mutabık" if (decision == "onay" and not mismatch) else "itirazlı"
    pkg["last_activity_at"] = ts
    state.setdefault("package_events", []).append({
        "at": ts, "actor": actor, "package_id": package_id, "action": f"yanıt:{decision}",
    })
    log_audit_event(state, actor, "package", package_id, f"yanıt:{decision}", detail=note.strip())
    return entry
