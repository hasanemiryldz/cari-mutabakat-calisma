"""Faz 3: Deterministic difference reason classifier and fixed closing taxonomy."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from itertools import combinations
import re
from typing import Any

from control import DIFF, MATCH, ONLY_A, ONLY_B, SINGLE, identity, value_for
from core.parsing import normalized

MAX_COMBINATIONS = 10_000
DEFAULT_VAT_RATES: tuple[int, ...] = (1, 10, 20)

CLOSURE_CATEGORIES: dict[str, str] = {
    "gercek_fark_duzeltildi": "Gerçek fark düzeltildi",
    "donem_kaymasi": "Dönem kayması",
    "mukerrer_kayit": "Mükerrer kayıt",
    "kdv_farki": "KDV farkı",
    "kur_para_birimi": "Kur / para birimi",
    "karsi_taraf_hatasi": "Karşı taraf hatası",
    "gereksiz_uyari": "Gereksiz uyarı",
    "diger": "Diğer",
}


def validate_closure(category: str, reason: str) -> tuple[str, str]:
    """Enforce both valid closing category and non-empty free-text reason."""
    cat = str(category or "").strip()
    txt = str(reason or "").strip()
    if cat not in CLOSURE_CATEGORIES:
        raise ValueError("Geçerli bir kapatma kategorisi seçin.")
    if not txt:
        raise ValueError("Kapatma gerekçesi zorunludur.")
    return cat, txt


def _loose_doc(row: dict[str, Any]) -> str:
    v = row["values"]
    raw = str(v.get("document") or v.get("voucher") or "").strip()
    return re.sub(r"[^a-z0-9]", "", normalized(raw))


def _is_vat_ratio_diff(val_a: int, val_b: int, vat_rates: tuple[int, ...]) -> bool:
    if val_a == 0 or val_b == 0 or (val_a > 0) != (val_b > 0):
        return False
    factors = [100, *(100 + r for r in vat_rates)]
    a_abs, b_abs = abs(val_a), abs(val_b)
    for f1 in factors:
        for f2 in factors:
            if f1 == f2:
                continue
            # Check a_abs / f1 ≈ b_abs / f2 within 2 kurus rounding tolerance
            if abs(a_abs * f2 - b_abs * f1) <= 2 * max(f1, f2):
                return True
    return False


def _date_gap(d1: str, d2: str) -> int:
    try:
        return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days)
    except (TypeError, ValueError):
        return 9999


def _find_one_to_many(
    singles: list[tuple[str, dict[str, Any], int]],
    targets: list[tuple[str, dict[str, Any], int]],
) -> tuple[dict[str, Any] | None, bool]:
    """Deterministic 1-to-N (N <= 3) subset sum with hard 10,000 combination cap."""
    checked = 0
    for s_side, s_row, s_val in singles:
        if s_val == 0:
            continue
        for size in (2, 3):
            for combo in combinations(targets, size):
                checked += 1
                if checked > MAX_COMBINATIONS:
                    return None, True
                if sum(item[2] for item in combo) == s_val:
                    ra = [s_row["number"]] if s_side == "a" else [r["number"] for _, r, _ in combo]
                    rb = [r["number"] for _, r, _ in combo] if s_side == "a" else [s_row["number"]]
                    return {
                        "code": "bire_cok_toplam",
                        "certainty": "olası",
                        "rows_a": sorted(ra),
                        "rows_b": sorted(rb),
                        "impact": 0,
                        "detail": f"1 satır karşı kaynaktaki {size} satırın toplamına eşit.",
                    }, False
    return None, False


def _out_of_period_docs(
    src: dict[str, Any] | None,
    spec: dict[str, Any],
    aliases: dict[str, str],
    token: str,
    currency: str,
) -> list[dict[str, Any]]:
    if not src:
        return []
    df = src["spec"]["date_field"]
    out: list[dict[str, Any]] = []
    for r in src["rows"]:
        v = r["values"]
        if v.get("currency") != currency:
            continue
        tok = identity(v, spec["group"])
        if aliases.get(tok, tok) != token:
            continue
        if not (spec["start"] <= v[df] <= spec["end"]):
            out.append(r)
    return out


def build_run_index(state: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    """Pre-index source rows by row number and out-of-period rows by (token, currency) for O(1) lookup."""
    spec = run["spec"]
    aliases = run.get("aliases") or {}
    index: dict[str, Any] = {"by_num_a": {}, "by_num_b": {}, "out_a": defaultdict(list), "out_b": defaultdict(list)}
    for role in ("a", "b"):
        sid = run.get(role)
        if not sid:
            continue
        src = state["sources"][sid]
        df = src["spec"]["date_field"]
        by_num = index[f"by_num_{role}"]
        out_map = index[f"out_{role}"]
        for r in src["rows"]:
            by_num[r["number"]] = r
            v = r["values"]
            if not (spec["start"] <= v[df] <= spec["end"]):
                tok = identity(v, spec["group"])
                out_map[(aliases.get(tok, tok), v.get("currency"))].append(r)
    return index


def classify_finding(
    state: dict[str, Any],
    run: dict[str, Any],
    finding: dict[str, Any],
    *,
    shift_days: int = 15,
    vat_rates: tuple[int, ...] = DEFAULT_VAT_RATES,
    run_index: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically classify DIFF / ONLY_* finding into proven ('kanıtlı') or possible ('olası') reasons."""
    if finding["result"] in (MATCH, SINGLE) or not run.get("b"):
        return []
    spec = run["spec"]
    src_a, src_b = state["sources"][run["a"]], state["sources"][run["b"]]
    aliases = run.get("aliases") or {}
    if run_index is not None:
        rows_a = sorted((run_index["by_num_a"][n] for n in (finding.get("used_a") or []) if n in run_index["by_num_a"]), key=lambda x: x["number"])
        rows_b = sorted((run_index["by_num_b"][n] for n in (finding.get("used_b") or []) if n in run_index["by_num_b"]), key=lambda x: x["number"])
    else:
        idx_a, idx_b = set(finding.get("used_a") or []), set(finding.get("used_b") or [])
        rows_a = sorted((r for r in src_a["rows"] if r["number"] in idx_a), key=lambda x: x["number"])
        rows_b = sorted((r for r in src_b["rows"] if r["number"] in idx_b), key=lambda x: x["number"])

    by_a: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows_a:
        by_a[_loose_doc(r)].append(r)
    for r in rows_b:
        by_b[_loose_doc(r)].append(r)

    reasons: list[dict[str, Any]] = []
    matched_a: set[int] = set()
    matched_b: set[int] = set()

    for doc in sorted((set(by_a) & set(by_b)) - {""}):
        la, lb = by_a[doc], by_b[doc]
        va = sum(value_for(r["values"], src_a, spec) for r in la)
        vb = sum(value_for(r["values"], src_b, spec) for r in lb)
        ra_n, rb_n = [r["number"] for r in la], [r["number"] for r in lb]
        matched_a.update(ra_n)
        matched_b.update(rb_n)
        if va == vb:
            continue
        if len(la) != len(lb):
            reasons.append({"code": "mukerrer_belge", "certainty": "kanıtlı", "rows_a": ra_n, "rows_b": rb_n, "impact": va - vb, "detail": f"Belge {doc} bir kaynakta mükerrer."})
        elif va == -vb and va != 0:
            reasons.append({"code": "ters_isaret", "certainty": "kanıtlı", "rows_a": ra_n, "rows_b": rb_n, "impact": va - vb, "detail": f"Belge {doc} ters işaretli."})
        elif _is_vat_ratio_diff(va, vb, vat_rates):
            reasons.append({"code": "kdv_orani_farki", "certainty": "olası", "rows_a": ra_n, "rows_b": rb_n, "impact": va - vb, "detail": f"Belge {doc} tutar oranı KDV farkına uyuyor."})
        else:
            reasons.append({"code": "tutar_farki", "certainty": "kanıtlı", "rows_a": ra_n, "rows_b": rb_n, "impact": va - vb, "detail": f"Belge {doc} farklı tutarlı."})

    rem_a = [r for r in rows_a if r["number"] not in matched_a]
    rem_b = [r for r in rows_b if r["number"] not in matched_b]

    # Period shift (±shift_days)
    if run_index is not None:
        out_b = run_index["out_b"].get((finding["token"], finding["currency"]), [])
        out_a = run_index["out_a"].get((finding["token"], finding["currency"]), [])
    else:
        out_b = _out_of_period_docs(src_b, spec, aliases, finding["token"], finding["currency"])
        out_a = _out_of_period_docs(src_a, spec, aliases, finding["token"], finding["currency"])
    df_a, df_b = src_a["spec"]["date_field"], src_b["spec"]["date_field"]
    for side, rem_list, out_list, src_own, src_oth, d_own, d_oth in (
        ("a", rem_a, out_b, src_a, src_b, df_a, df_b),
        ("b", rem_b, out_a, src_b, src_a, df_b, df_a),
    ):
        for r in list(rem_list):
            ld = _loose_doc(r)
            val = value_for(r["values"], src_own, spec)
            hit = next(
                (o for o in out_list if ld and _loose_doc(o) == ld and value_for(o["values"], src_oth, spec) == val
                 and _date_gap(r["values"][d_own], o["values"][d_oth]) <= shift_days),
                None,
            )
            if hit:
                rem_list.remove(r)
                reasons.append({
                    "code": "donem_kaymasi", "certainty": "kanıtlı",
                    "rows_a": [r["number"]] if side == "a" else [hit["number"]],
                    "rows_b": [hit["number"]] if side == "a" else [r["number"]],
                    "impact": val if side == "a" else -val,
                    "detail": f"Belge {ld} karşı kaynakta ±{shift_days} gün içinde dönem dışında.",
                })

    # 1-to-N / N-to-1 bounded combination check
    if rem_a and rem_b:
        sa = [("a", r, value_for(r["values"], src_a, spec)) for r in rem_a]
        sb = [("b", r, value_for(r["values"], src_b, spec)) for r in rem_b]
        match1, cap1 = _find_one_to_many(sa, sb)
        match2, cap2 = (None, False) if (match1 or cap1) else _find_one_to_many(sb, sa)
        if match1 or match2:
            hit_c = match1 or match2
            reasons.append(hit_c)
            rem_a = [r for r in rem_a if r["number"] not in hit_c["rows_a"]]
            rem_b = [r for r in rem_b if r["number"] not in hit_c["rows_b"]]
        elif cap1 or cap2:
            reasons.append({"code": "aciklanamadi", "certainty": "olası", "rows_a": [r["number"] for r in rem_a], "rows_b": [r["number"] for r in rem_b], "impact": finding["delta"] or 0, "detail": "Kombinasyon üst sınırı (10.000) aşıldı."})
            return reasons

    for r in rem_a:
        val = value_for(r["values"], src_a, spec)
        if val != 0:
            reasons.append({"code": "tek_tarafli_belge", "certainty": "kanıtlı", "rows_a": [r["number"]], "rows_b": [], "impact": val, "detail": f"Yalnız A kaynağında (satır {r['number']})."})
    for r in rem_b:
        val = value_for(r["values"], src_b, spec)
        if val != 0:
            reasons.append({"code": "tek_tarafli_belge", "certainty": "kanıtlı", "rows_a": [], "rows_b": [r["number"]], "impact": -val, "detail": f"Yalnız B kaynağında (satır {r['number']})."})

    if not reasons and finding["result"] in (DIFF, ONLY_A, ONLY_B):
        reasons.append({"code": "aciklanamadi", "certainty": "olası", "rows_a": [r["number"] for r in rows_a], "rows_b": [r["number"] for r in rows_b], "impact": finding["delta"] or 0, "detail": "Neden sınıflandırılamadı."})
    return reasons
