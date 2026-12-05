"""Faz C: 3-way matching (ledger <-> invoice <-> bank), open-item aging, Ba-Bs, and KDV declaration reconciliation."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from io import BytesIO
from itertools import combinations
import re
from typing import Any
import xlsxwriter

from core.parsing import normalized
from intake.cleaners import canonical_title
from invoices.rules import load_rules

MAX_BANK_COMBOS = 10_000


def _norm_doc(val: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", normalized(val))


def _days_diff(d1: str, d2: str) -> int:
    try:
        return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days)
    except (TypeError, ValueError):
        return 9999


def _bank_matches_party(bank_desc: str, inv: dict[str, Any]) -> bool:
    desc_norm = normalized(bank_desc)
    desc_alnum = re.sub(r"[^a-z0-9]", "", desc_norm)
    inv_doc = _norm_doc(inv.get("invoice_id"))
    if inv_doc and inv_doc in desc_alnum:
        return True
    vkn = re.sub(r"\D", "", str(inv.get("supplier_vkn") or ""))
    if vkn and vkn in desc_alnum:
        return True
    ctitle = canonical_title(str(inv.get("counterparty_title") or ""))
    return bool(ctitle and len(ctitle) >= 4 and ctitle in canonical_title(bank_desc))


def three_way_match(
    invoices: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
    bank_rows: list[dict[str, Any]],
    *,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """O(N) 3-way matching: ledger <-> invoice <-> bank (with <=3-row 10k-cap combination check)."""
    cfg = rules or load_rules()
    day_win = int(cfg.get("bank_match_days", 10))
    ledger_docs = {_norm_doc(r.get("document")) for r in ledger_rows} - {""}

    # Index bank rows by (currency, amount_kurus) for O(1) exact 1-to-1 matching
    bank_by_cur_amt: dict[tuple[str, int], list[int]] = defaultdict(list)
    for b_idx, br in enumerate(bank_rows):
        bank_by_cur_amt[(str(br.get("currency") or "TRY").upper(), abs(int(br.get("amount_kurus") or 0)))].append(b_idx)

    used_bank: set[int] = set()
    matched_items: list[dict[str, Any]] = []
    unpaid_invoices: list[dict[str, Any]] = []

    for inv in invoices:
        cur = str(inv.get("currency") or "TRY").upper()
        amt = abs(int(inv.get("payable_kurus") or 0))
        in_ledger = _norm_doc(inv.get("invoice_id")) in ledger_docs
        hit_idx = None
        for b_idx in bank_by_cur_amt.get((cur, amt), []):
            if b_idx in used_bank:
                continue
            br = bank_rows[b_idx]
            if _days_diff(str(inv.get("issue_date") or ""), str(br.get("date") or "")) <= day_win and _bank_matches_party(str(br.get("description") or ""), inv):
                hit_idx = b_idx
                break
        if hit_idx is not None:
            used_bank.add(hit_idx)
            status = "kayıtlı ve ödenmiş" if in_ledger else "ödenmiş ama kayıtsız"
            matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "status": status, "bank_indices": [hit_idx]})
        else:
            unpaid_invoices.append({**inv, "_in_ledger": in_ledger})

    # Partial / 1-to-N (up to 3 bank rows) on remaining unmatched bank rows (grouped by currency)
    rem_bank_by_cur: dict[str, list[int]] = defaultdict(list)
    for b_idx, br in enumerate(bank_rows):
        if b_idx not in used_bank:
            rem_bank_by_cur[str(br.get("currency") or "TRY").upper()].append(b_idx)

    for inv in unpaid_invoices:
        cur = str(inv.get("currency") or "TRY").upper()
        amt = abs(int(inv.get("payable_kurus") or 0))
        in_ledger = bool(inv["_in_ledger"])
        cands = [
            b_idx for b_idx in rem_bank_by_cur.get(cur, [])
            if b_idx not in used_bank
            and _days_diff(str(inv.get("issue_date") or ""), str(bank_rows[b_idx].get("date") or "")) <= day_win
            and _bank_matches_party(str(bank_rows[b_idx].get("description") or ""), inv)
        ]
        found_combo = None
        cap_hit = False
        checked = 0
        if len(cands) >= 2:
            for size in (2, 3):
                for combo in combinations(cands, size):
                    checked += 1
                    if checked > MAX_BANK_COMBOS:
                        cap_hit = True
                        break
                    if sum(abs(int(bank_rows[i].get("amount_kurus") or 0)) for i in combo) == amt:
                        found_combo = list(combo)
                        break
                if found_combo or cap_hit:
                    break

        if found_combo:
            used_bank.update(found_combo)
            status = "kayıtlı ve ödenmiş" if in_ledger else "ödenmiş ama kayıtsız"
            matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "status": status, "bank_indices": found_combo})
        elif cap_hit:
            matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "status": "aciklanamadi", "bank_indices": []})
        elif cands:
            paid = sum(abs(int(bank_rows[i].get("amount_kurus") or 0)) for i in cands if abs(int(bank_rows[i].get("amount_kurus") or 0)) < amt)
            if 0 < paid < amt:
                used_bank.update(cands)
                matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "paid_kurus": paid, "status": "kısmi ödeme", "bank_indices": cands})
            else:
                matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "status": "kayıtlı ve açık" if in_ledger else "kayıtsız ve açık", "bank_indices": []})
        else:
            matched_items.append({"invoice_id": inv["invoice_id"], "currency": cur, "amount_kurus": amt, "status": "kayıtlı ve açık" if in_ledger else "kayıtsız ve açık", "bank_indices": []})

    unmatched_bank = [
        {"bank_index": i, "date": br.get("date"), "currency": str(br.get("currency") or "TRY").upper(),
         "amount_kurus": int(br.get("amount_kurus") or 0), "description": br.get("description", ""), "status": "eşleşmeyen ödeme"}
        for i, br in enumerate(bank_rows) if i not in used_bank
    ]
    return {"items": matched_items, "unmatched_bank": unmatched_bank}


def open_item_aging(
    invoices: list[dict[str, Any]],
    paid_invoice_ids: set[str],
    *,
    as_of: date,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Age open invoices by counterparty and currency using configurable buckets from rules.json."""
    cfg = rules or load_rules()
    edges = sorted(int(x) for x in cfg.get("aging_buckets", [30, 60, 90]))
    labels = [f"0–{edges[0]}", *(f"{edges[i] + 1}–{edges[i + 1]}" for i in range(len(edges) - 1)), f"{edges[-1]}+"]
    table: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {lbl: 0 for lbl in labels})
    f16_findings: list[dict[str, Any]] = []

    for inv in invoices:
        if inv.get("invoice_id") in paid_invoice_ids:
            continue
        due_str = str(inv.get("due_date") or inv.get("issue_date") or "")
        try:
            age = max(0, (as_of - date.fromisoformat(due_str)).days)
        except ValueError:
            age = 0
        chosen = labels[-1]
        for idx, edge in enumerate(edges):
            if age <= edge:
                chosen = labels[idx]
                break
        party = str(inv.get("supplier_vkn") or inv.get("counterparty") or "")
        cur = str(inv.get("currency") or "TRY").upper()
        amt = abs(int(inv.get("payable_kurus") or 0))
        table[(party, cur)][chosen] += amt
        if inv.get("due_date") and as_of.isoformat() > str(inv["due_date"]):
            f16_findings.append({
                "code": "F16", "severity": "uyarı", "certainty": "kanıtlı",
                "invoice_id": inv["invoice_id"], "counterparty": party, "currency": cur,
                "amount_kurus": amt, "evidence": f"Vade: {inv['due_date']} ({age} gün)",
                "detail": f"Vadesi geçmiş açık fatura ({age} gün).",
            })

    rows = [{"counterparty": p, "currency": c, "buckets": b, "total_kurus": sum(b.values())} for (p, c), b in sorted(table.items())]
    return {"as_of": as_of.isoformat(), "buckets": labels, "rows": rows, "f16_findings": f16_findings}


def export_aging_xlsx(aging_data: dict[str, Any]) -> bytes:
    """Export open-item aging report to Excel."""
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Yaşlandırma")
        ws.write_row(0, 0, ["Karşı Taraf", "Para Birimi", *aging_data["buckets"], "Toplam"])
        for idx, row in enumerate(aging_data["rows"], 1):
            ws.write_string(idx, 0, row["counterparty"])
            ws.write_string(idx, 1, row["currency"])
            for c_i, lbl in enumerate(aging_data["buckets"], 2):
                ws.write_number(idx, c_i, row["buckets"][lbl] / 100)
            ws.write_number(idx, 2 + len(aging_data["buckets"]), row["total_kurus"] / 100)
    return buf.getvalue()


def babs_report(
    invoices: list[dict[str, Any]],
    period_ym: str,
    *,
    rules: dict[str, Any] | None = None,
    counterparty_babs: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Compute monthly TRY tax-exclusive Ba-Bs sums; keep non-TRY separate and never mix."""
    cfg = rules or load_rules()
    threshold = int(cfg.get("babs_threshold_kurus", 500000))
    try_sums: dict[str, dict[str, int]] = defaultdict(lambda: {"count": 0, "tax_exclusive_kurus": 0})
    foreign_items: list[dict[str, Any]] = []

    for inv in invoices:
        if not str(inv.get("issue_date") or "").startswith(period_ym):
            continue
        cur = str(inv.get("currency") or "TRY").upper()
        party = str(inv.get("supplier_vkn") or inv.get("counterparty") or "")
        excl = abs(int(inv.get("tax_exclusive_kurus") or 0))
        if cur != "TRY":
            foreign_items.append({"counterparty": party, "currency": cur, "invoice_id": inv.get("invoice_id"), "tax_exclusive_kurus": excl})
            continue
        try_sums[party]["count"] += 1
        try_sums[party]["tax_exclusive_kurus"] += excl

    above: list[dict[str, Any]] = []
    f17_findings: list[dict[str, Any]] = []
    for party, info in sorted(try_sums.items()):
        if info["tax_exclusive_kurus"] >= threshold:
            cp_val = (counterparty_babs or {}).get(party)
            diff = (info["tax_exclusive_kurus"] - cp_val) if cp_val is not None else None
            above.append({"counterparty": party, "currency": "TRY", **info, "counterparty_reported_kurus": cp_val, "diff_kurus": diff})
            f17_findings.append({
                "code": "F17", "severity": "bilgi", "certainty": "kanıtlı",
                "invoice_id": "", "counterparty": party, "currency": "TRY",
                "amount_kurus": info["tax_exclusive_kurus"], "evidence": f"{period_ym} ({info['count']} belge)",
                "detail": f"Ba-Bs eşiği ({threshold} kuruş) aşıldı.",
            })
    return {
        "period": period_ym,
        "threshold_kurus": threshold,
        "advisory": cfg.get("advisory", ""),
        "above_threshold": above,
        "foreign_currency_separate": foreign_items,
        "f17_findings": f17_findings,
    }


def kdv_declaration_reconcile(
    invoices: list[dict[str, Any]],
    declared_kdv_kurus: int,
    period_ym: str,
) -> dict[str, Any]:
    """Compare user-entered KDV declaration against explicitly deductible invoices; exclude ambiguous flags."""
    deductible_sum = 0
    deductible_count = 0
    ambiguous: list[dict[str, Any]] = []
    for inv in invoices:
        if not str(inv.get("issue_date") or "").startswith(period_ym):
            continue
        if str(inv.get("currency") or "TRY").upper() != "TRY":
            continue
        flag = inv.get("deductible")
        if flag is True:
            deductible_sum += int(inv.get("tax_amount_kurus") or 0)
            deductible_count += 1
        elif flag is None:
            ambiguous.append({"invoice_id": inv.get("invoice_id"), "tax_amount_kurus": int(inv.get("tax_amount_kurus") or 0)})

    delta = int(declared_kdv_kurus) - deductible_sum
    f18 = []
    if delta != 0:
        f18.append({
            "code": "F18", "severity": "uyarı", "certainty": "kanıtlı",
            "invoice_id": "", "counterparty": "", "currency": "TRY",
            "amount_kurus": delta, "evidence": f"{period_ym} KDV karşılaştırması",
            "detail": f"Beyan tutarı ({declared_kdv_kurus}) ile indirilebilir fatura KDV toplamı ({deductible_sum}) farkı: {delta} kuruş.",
        })
    return {
        "period": period_ym,
        "declared_kdv_kurus": int(declared_kdv_kurus),
        "deductible_sum_kurus": deductible_sum,
        "deductible_count": deductible_count,
        "delta_kurus": delta,
        "ambiguous_invoices": ambiguous,
        "ambiguous_count": len(ambiguous),
        "note": "Bu karşılaştırma yalnızca bilgi amaçlıdır; beyanın doğru veya yanlış olduğuna dair hüküm vermez.",
        "f18_findings": f18,
    }
