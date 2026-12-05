"""Faz B: Deterministic Invoice Control Engine (F01-F15 + hooks for F16-F18) with injectable as_of clock."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import re
from statistics import median
from typing import Any

from core.parsing import normalized
from intake.cleaners import validate_tckn, validate_vkn
from invoices.rules import load_rules


def _finding(
    code: str,
    severity: str,
    certainty: str,
    inv: dict[str, Any],
    detail: str,
    amount_kurus: int | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "certainty": certainty,
        "invoice_id": str(inv.get("invoice_id") or ""),
        "counterparty": str(inv.get("supplier_vkn") or inv.get("counterparty") or ""),
        "currency": str(inv.get("currency") or "TRY"),
        "amount_kurus": inv.get("payable_kurus", 0) if amount_kurus is None else amount_kurus,
        "evidence": str(inv.get("evidence") or inv.get("source_ref") or inv.get("invoice_id") or ""),
        "detail": detail,
        "can_draft_journal": certainty == "kanıtlı",
    }


def _check_single_invoice(
    inv: dict[str, Any],
    pattern: re.Pattern[str],
    rules: dict[str, Any],
    as_of: date,
    period_start: str,
    period_end: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    inv_id = str(inv.get("invoice_id") or "").strip()
    if not pattern.fullmatch(inv_id):
        out.append(_finding("F01", "hata", "kanıtlı", inv, f"Fatura numarası desene uymuyor: {inv_id}"))

    # F05: Math check
    excl = int(inv.get("tax_exclusive_kurus") or 0)
    tax = int(inv.get("tax_amount_kurus") or 0)
    payable = int(inv.get("payable_kurus") or 0)
    lines = inv.get("lines") or []
    tol = int(rules.get("math_tolerance_kurus_per_line", 1)) * max(1, len(lines))
    if abs((excl + tax) - payable) > tol:
        out.append(_finding("F05", "hata", "kanıtlı", inv, f"Matrah ({excl}) + KDV ({tax}) ≠ Toplam ({payable}).", payable - (excl + tax)))
    elif lines and abs(sum(int(x) for x in lines) - excl) > tol:
        out.append(_finding("F05", "hata", "kanıtlı", inv, "Satır toplamları matrahla uyuşmuyor.", excl - sum(int(x) for x in lines)))

    # F06: VAT rate check
    vat_rates = set(int(r) for r in rules["vat_rates"])
    explicit_rate = inv.get("vat_rate")
    if explicit_rate is not None:
        if int(explicit_rate) not in vat_rates:
            out.append(_finding("F06", "hata", "kanıtlı", inv, f"Tanımsız KDV oranı: %{explicit_rate}"))
    elif excl > 0 and not inv.get("withholding") and not inv.get("exemption_code"):
        implied = round((tax * 100) / excl)
        if implied not in vat_rates and abs(tax - round(excl * implied / 100)) <= max(2, tol):
            out.append(_finding("F06", "hata", "kanıtlı", inv, f"Hesaplanan KDV oranı tanımsız: %{implied}"))

    # F07: VKN/TCKN checksum (warning only)
    vkn = re.sub(r"\D", "", str(inv.get("supplier_vkn") or ""))
    if (len(vkn) == 10 and not validate_vkn(vkn)) or (len(vkn) == 11 and not validate_tckn(vkn)):
        out.append(_finding("F07", "uyarı", "kanıtlı", inv, f"VKN/TCKN sağlama uyarısı: {vkn}"))

    # F08: Date checks
    iss_str = str(inv.get("issue_date") or "")
    try:
        iss_d = date.fromisoformat(iss_str)
        if iss_d > as_of:
            out.append(_finding("F08", "hata", "kanıtlı", inv, f"Gelecek tarihli fatura: {iss_str} > {as_of.isoformat()}"))
        if period_start and period_end and not (period_start <= iss_str <= period_end):
            out.append(_finding("F08", "uyarı", "kanıtlı", inv, f"Kontrol dönemi dışında fatura: {iss_str}"))
        rec_str = str(inv.get("record_date") or "")
        if rec_str:
            gap = abs((date.fromisoformat(rec_str) - iss_d).days)
            if gap > int(rules.get("max_date_gap_days", 15)):
                out.append(_finding("F08", "uyarı", "kanıtlı", inv, f"Kayıt ve belge tarihi farkı {gap} gün."))
    except ValueError:
        out.append(_finding("F08", "hata", "kanıtlı", inv, f"Geçersiz fatura tarihi: {iss_str}"))

    # F12: FX check (never mixed into totals!)
    cur = str(inv.get("currency") or "TRY").upper()
    if cur != "TRY" and ("fx_rate" in inv or "try_equivalent_kurus" in inv):
        rate = inv.get("fx_rate")
        try_eq = inv.get("try_equivalent_kurus")
        if rate is None or float(rate) <= 0:
            out.append(_finding("F12", "hata", "kanıtlı", inv, f"{cur} faturasında kur eksik."))
        elif try_eq is not None:
            expected_try = int(round(payable * float(rate)))
            if abs(int(try_eq) - expected_try) > int(rules.get("fx_tolerance_kurus", 5)):
                out.append(_finding("F12", "hata", "kanıtlı", inv, f"TRY karşılığı ({try_eq}) ≠ tutar × kur ({expected_try})."))

    # F13: Withholding / exemption VAT consistency (ALWAYS 'olası')
    if (inv.get("withholding") or inv.get("exemption_code")) and excl > 0:
        if inv.get("exemption_code") and tax > 0:
            out.append(_finding("F13", "uyarı", "olası", inv, "İstisna kodu dolu olmasına rağmen KDV tutarı sıfırdan büyük."))
        elif inv.get("withholding") and tax == 0:
            out.append(_finding("F13", "uyarı", "olası", inv, "Tevkifat alanı dolu ancak KDV tutarı sıfır."))

    return out


def _check_cross_invoice(
    invoices: list[dict[str, Any]],
    rules: dict[str, Any],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    by_vkn_id: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_vkn_amt_date: dict[tuple[str, int, str, str], list[dict[str, Any]]] = defaultdict(list)
    series_seqs: dict[tuple[str, str, str], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    by_id_map: dict[str, dict[str, Any]] = {}
    by_party_cur: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for inv in invoices:
        vkn = str(inv.get("supplier_vkn") or "")
        iid = str(inv.get("invoice_id") or "")
        cur = str(inv.get("currency") or "TRY").upper()
        pay = int(inv.get("payable_kurus") or 0)
        by_vkn_id[(vkn, iid)].append(inv)
        by_vkn_amt_date[(vkn, pay, str(inv.get("issue_date") or ""), cur)].append(inv)
        by_id_map[iid] = inv
        by_party_cur[(vkn, cur)].append(inv)
        if len(iid) == 16 and iid[3:].isdigit():
            series_seqs[(vkn, iid[:3], iid[3:7])].append((int(iid[7:]), inv))

    # F03: Exact duplicate
    for (vkn, iid), items in sorted(by_vkn_id.items()):
        if iid and len(items) > 1:
            out.append(_finding("F03", "hata", "kanıtlı", items[1], f"Mükerrer fatura numarası: {iid} ({len(items)} kez)."))

    # F04: Possible duplicate (same VKN + amount + date, different id)
    for key_t, items in sorted(by_vkn_amt_date.items()):
        ids = {str(x.get("invoice_id") or "") for x in items}
        if len(ids) > 1:
            out.append(_finding("F04", "uyarı", "olası", items[1], f"Aynı VKN/tutar/tarihte farklı fatura numaraları: {', '.join(sorted(ids))}."))

    # F02: Sequence gap within same (vkn, series, year)
    for (vkn, ser, yr), seq_items in sorted(series_seqs.items()):
        nums = sorted({n for n, _ in seq_items})
        if len(nums) >= 2 and (nums[-1] - nums[0]) < 10000:
            missing = [f"{ser}{yr}{m:09d}" for m in range(nums[0], nums[-1] + 1) if m not in set(nums)]
            if missing:
                out.append(_finding("F02", "uyarı", "kanıtlı", seq_items[0][1], f"Seri boşluğu ({ser}{yr}): eksik {', '.join(missing[:10])}", 0))

    # F09: Return / credit invoice checks
    for inv in invoices:
        if str(inv.get("invoice_type") or "").upper() in ("IADE", "DUZELTME"):
            ref_id = str(inv.get("ref_invoice_id") or "").strip()
            orig = by_id_map.get(ref_id) if ref_id else None
            if not orig:
                out.append(_finding("F09", "hata", "kanıtlı", inv, f"İade faturasının asıl faturası ({ref_id or 'yok'}) bulunamadı."))
            else:
                if int(inv.get("payable_kurus") or 0) > int(orig.get("payable_kurus") or 0):
                    out.append(_finding("F09", "hata", "kanıtlı", inv, f"İade tutarı asıl fatura ({ref_id}) tutarından büyük."))
                if str(inv.get("currency")).upper() != str(orig.get("currency")).upper():
                    out.append(_finding("F09", "hata", "kanıtlı", inv, f"İade para birimi asıl fatura ({ref_id}) ile farklı."))

    # F14: MAD anomaly (>=6 samples) & F15: Round amount series
    min_n = int(rules.get("anomaly_min_samples", 6))
    mad_mult = float(rules.get("anomaly_mad_multiplier", 3.5))
    round_min = int(rules.get("round_amount_min_kurus", 100000))
    round_cnt = int(rules.get("round_amount_min_count", 3))
    for (vkn, cur), items in sorted(by_party_cur.items()):
        if len(items) >= min_n:
            vals = [abs(int(x.get("payable_kurus") or 0)) for x in items]
            med = median(vals)
            mad = median([abs(v - med) for v in vals])
            scale = 1.4826 * mad
            if scale > 0:
                for x in items:
                    v = abs(int(x.get("payable_kurus") or 0))
                    if abs(v - med) > mad_mult * scale:
                        out.append(_finding("F14", "uyarı", "olası", x, f"Cari tutar anomalisi (medyan={int(med)}, tutar={v})."))
        rounds = [x for x in items if int(x.get("payable_kurus") or 0) >= round_min and int(x.get("payable_kurus") or 0) % round_min == 0]
        if len(rounds) >= round_cnt:
            out.append(_finding("F15", "bilgi", "olası", rounds[-1], f"{len(rounds)} adet yuvarlak tutarlı fatura serisi tespit edildi.", 0))

    return out


def _check_ledger_links(
    invoices: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if ledger_rows is None:
        return []
    out: list[dict[str, Any]] = []
    ledger_docs = {re.sub(r"[^a-z0-9]", "", normalized(r.get("document") or "")) for r in ledger_rows} - {""}
    inv_docs = {re.sub(r"[^a-z0-9]", "", normalized(i.get("invoice_id") or "")) for i in invoices} - {""}

    for inv in invoices:
        key_doc = re.sub(r"[^a-z0-9]", "", normalized(inv.get("invoice_id") or ""))
        if key_doc and key_doc not in ledger_docs:
            out.append(_finding("F10", "hata", "kanıtlı", inv, f"Kayıtsız fatura: {inv.get('invoice_id')} muhasebe ekstresinde yok."))

    for row in ledger_rows:
        doc = str(row.get("document") or "").strip()
        key_doc = re.sub(r"[^a-z0-9]", "", normalized(doc))
        is_inv_like = bool(row.get("is_invoice")) or doc.upper().startswith(("FTR", "ABC", "GIB", "FAT"))
        if is_inv_like and key_doc and key_doc not in inv_docs:
            pseudo = {
                "invoice_id": doc, "supplier_vkn": row.get("tax_id") or row.get("account") or "",
                "currency": row.get("currency") or "TRY", "payable_kurus": row.get("amount_kurus") or row.get("debit") or 0,
                "evidence": f"Ekstre satır {row.get('number', '?')}",
            }
            out.append(_finding("F11", "uyarı", "kanıtlı", pseudo, f"Faturasız kayıt: {doc} fatura listesinde yok."))
    return out


def check_invoices(
    invoices: list[dict[str, Any]],
    *,
    ledger_rows: list[dict[str, Any]] | None = None,
    as_of: date | None = None,
    period_start: str = "",
    period_end: str = "",
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run all deterministic invoice checks (F01-F15) and return findings + per-currency severity summary."""
    cfg = rules or load_rules()
    ref_date = as_of or date(2026, 10, 31)
    pattern = re.compile(cfg["invoice_number_pattern"])

    findings: list[dict[str, Any]] = []
    for inv in invoices:
        findings.extend(_check_single_invoice(inv, pattern, cfg, ref_date, period_start, period_end))
    findings.extend(_check_cross_invoice(invoices, cfg))
    findings.extend(_check_ledger_links(invoices, ledger_rows))

    summary: dict[str, dict[str, int]] = {}
    for f in findings:
        cur = f["currency"]
        bucket = summary.setdefault(cur, {"hata": 0, "uyarı": 0, "bilgi": 0, "impact_abs_kurus": 0})
        bucket[f["severity"]] = bucket.get(f["severity"], 0) + 1
        bucket["impact_abs_kurus"] += abs(int(f["amount_kurus"] or 0))

    return {
        "as_of": ref_date.isoformat(),
        "advisory": cfg.get("advisory", ""),
        "invoice_count": len(invoices),
        "finding_count": len(findings),
        "summary_by_currency": dict(sorted(summary.items())),
        "findings": findings,
    }
