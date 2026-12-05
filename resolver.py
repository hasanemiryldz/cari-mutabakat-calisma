"""Faz 4: Deterministic resolution cards ('Ne yapmalıyım?'), currency-grouped prioritization, and draft journal XLSX."""

from __future__ import annotations

from datetime import date
from io import BytesIO
import json
from pathlib import Path
from typing import Any
import xlsxwriter

from core.parsing import normalized
from reasons import build_run_index, classify_finding

PLAYBOOK_PATH = Path(__file__).resolve().parent / "playbook.json"
DRAFT_DISCLAIMER = "TASLAK, ERP'ye doğrudan aktarılabilir biçim değildir"


def load_playbook(path: str | Path | None = None) -> dict[str, Any]:
    """Load editable versioned playbook JSON."""
    target = Path(path) if path else PLAYBOOK_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if "version" not in data or not isinstance(data.get("templates"), dict):
        raise ValueError("Oyun kitabı (playbook.json) biçimi geçersiz.")
    return data


def _format_kurus(value: int | None, currency: str) -> str:
    if value is None:
        return "—"
    sign = "-" if value < 0 else ""
    whole, cents = divmod(abs(value), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{cents:02d} {currency}"


def _suggest_owner(state: dict[str, Any], company: str) -> str:
    rules = ((state.get("desk") or {}).get("rules") or {}).values()
    comp_norm = normalized(company)
    for rule in rules:
        if normalized(rule.get("company")) == comp_norm and rule.get("owner"):
            return str(rule["owner"])
    return ""


def build_resolution_card(
    state: dict[str, Any],
    run: dict[str, Any],
    finding: dict[str, Any],
    *,
    playbook: dict[str, Any] | None = None,
    recurring_tokens: set[str] | None = None,
    today: date | None = None,
    run_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build deterministic 'Ne yapmalıyım?' card without mutating or closing the finding."""
    pb = playbook or load_playbook()
    reasons = classify_finding(state, run, finding, run_index=run_index)
    primary = reasons[0] if reasons else {
        "code": "aciklanamadi", "certainty": "olası",
        "rows_a": finding.get("rows_a", []), "rows_b": finding.get("rows_b", []),
        "impact": finding.get("delta") or 0, "detail": "Açıklanamadı.",
    }
    code = primary["code"]
    tpl = pb["templates"].get(code)
    if not tpl:
        raise ValueError(f"Oyun kitabında '{code}' nedeni için şablon eksik.")

    ev_parts = []
    if primary["rows_a"]:
        ev_parts.append("A satır " + ",".join(map(str, primary["rows_a"][:5])))
    if primary["rows_b"]:
        ev_parts.append("B satır " + ",".join(map(str, primary["rows_b"][:5])))
    ev_str = " / ".join(ev_parts) or "satır yok"

    ref_today = today or date.today()
    try:
        age_days = max(0, (ref_today - date.fromisoformat(finding["period"])).days)
    except ValueError:
        age_days = 0

    amt_str = _format_kurus(finding.get("delta"), finding["currency"])
    draft_msg = tpl["message"].format(
        title=finding["title"], period=finding["period"], amount=amt_str, evidence=ev_str
    )
    return {
        "finding_id": finding["id"],
        "token": finding["token"],
        "title": finding["title"],
        "period": finding["period"],
        "currency": finding["currency"],
        "playbook_version": pb["version"],
        "reason_code": code,
        "certainty": primary["certainty"],
        "evidence_rows": {"a": primary["rows_a"], "b": primary["rows_b"]},
        "next_step": tpl["next_step"],
        "suggested_owner": _suggest_owner(state, run["spec"]["company"]),
        "required_document": tpl["required_document"],
        "draft_message": draft_msg,
        "estimated_impact_kurus": finding.get("delta") or 0,
        "closing_condition": tpl["closing_condition"],
        "age_days": age_days,
        "is_recurring": finding["token"] in (recurring_tokens or set()),
        "can_draft_journal": primary["certainty"] == "kanıtlı",
    }


def build_run_cards(
    state: dict[str, Any],
    run: dict[str, Any],
    *,
    playbook: dict[str, Any] | None = None,
    recurring_tokens: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Build resolution cards for all findings in a run using a shared O(1) row index."""
    pb = playbook or load_playbook()
    idx = build_run_index(state, run)
    ref_today = date.today()
    return [
        build_resolution_card(
            state, run, f, playbook=pb, recurring_tokens=recurring_tokens, today=ref_today, run_index=idx
        )
        for f in run["results"]
    ]


def prioritize_cards(cards: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Deterministically group by currency, then sort by abs(impact) desc, age desc, recurring, token."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        grouped.setdefault(card["currency"], []).append(card)
    for cur in list(grouped):
        grouped[cur].sort(
            key=lambda c: (-abs(c["estimated_impact_kurus"]), -c["age_days"], not c["is_recurring"], c["token"])
        )
    return dict(sorted(grouped.items()))


def export_draft_journal_xlsx(cards: list[dict[str, Any]], *, approved: bool = False) -> bytes:
    """Export draft journal XLSX ONLY for proven ('kanıtlı') cards after explicit user approval."""
    if not approved:
        raise ValueError("Düzeltme kaydı taslağı üretmek için kullanıcı onayı zorunludur.")
    if any(c.get("certainty") != "kanıtlı" for c in cards):
        raise ValueError("Yalnızca 'kanıtlı' nedenler için düzeltme kaydı taslağı üretilebilir.")
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Düzeltme Taslağı")
        warn = book.add_format({"bold": True, "bg_color": "#FFF3CD", "font_color": "#7C2D12", "border": 1})
        head = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF"})
        num = book.add_format({"num_format": "#,##0.00"})
        ws.merge_range(0, 0, 0, 5, DRAFT_DISCLAIMER, warn)
        ws.write_row(2, 0, ["Cari", "Para birimi", "Borç", "Alacak", "Açıklama", "İlgili belge"], head)
        for idx, c in enumerate(cards, 3):
            imp = int(c["estimated_impact_kurus"])
            debit = abs(imp) / 100 if imp < 0 else 0.0
            credit = abs(imp) / 100 if imp > 0 else 0.0
            ws.write_string(idx, 0, f"{c['title']} ({c['token']})")
            ws.write_string(idx, 1, c["currency"])
            ws.write_number(idx, 2, debit, num)
            ws.write_number(idx, 3, credit, num)
            ws.write_string(idx, 4, f"Mutabakat taslak düzeltme · {c['reason_code']}")
            ws.write_string(idx, 5, str(c["evidence_rows"]))
    return buf.getvalue()
