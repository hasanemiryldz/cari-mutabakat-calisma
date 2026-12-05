"""Deterministic difference explanation, period rollover, unexplained-diff report, and quick-import inference.

All monetary values are integer kuruş. Zero LLM calls, zero external dependencies beyond stdlib + xlsxwriter.
"""

from collections import Counter, defaultdict
from datetime import date
from io import BytesIO
from itertools import combinations
import re
import xlsxwriter

from control import MATCH, SINGLE, ONLY_A, ONLY_B, DIFF, AMBIG, STATUSES, identity, value_for
from file_reader import day
from sources import FIELDS, norm, read_payload
from storage import now

DISCLAIMER = "Bu bulgu deterministik bir olası neden önerisidir; tek başına muhasebe veya hukuki kanıt oluşturmaz."
COMBINATION_NOTE = "Yalnızca olası kombinasyon önerisidir; otomatik eşleştirme yapılmaz ve kesin kanıt değildir."
UNEXPLAINED_ADVISORY = (
    "Açıklanamayan farkın kapatılması muhasebesel ve vergisel sonuç doğurabilir; karar mali müşavire aittir."
)

HYPOTHESIS_LABELS = {
    "tek_taraf_a": "Tek tarafta olan belge (yalnız A)",
    "tek_taraf_b": "Tek tarafta olan belge (yalnız B)",
    "farkli_tutar": "Aynı belge farklı tutar",
    "ters_isaret": "Ters işaret (borç/alacak yönü)",
    "mukerrer": "Mükerrer kayıt",
    "donem_kaymasi": "Tarih / dönem kayması (yoldaki kayıt)",
    "farkli_para_birimi": "Farklı para birimi etiketi",
    "iade_iptal_cifti": "İade / iptal çifti",
    "belge_no_bicimi": "Belge numarası biçim farkı",
    "kombinasyon": "Olası satır kombinasyonu (en fazla 3 satır)",
    "aciklanamiyor": "Açıklanamıyor",
}

RETURN_KEYWORDS = ("iade", "iptal", "iad-", "credit note", "ters kayıt", "ters kayit", "storno")
ADJUSTMENT_KEYWORDS = ("düzeltme", "duzeltme", "duz-", "fark kaydı", "fark kaydi", "manuel", "açıklamasız")

FIELD_ALIASES = {
    "title": ["unvan", "cari unvan", "cari adı", "firma adı", "müşteri adı", "hesap adı", "cari ad"],
    "account": ["cari kod", "cari kodu", "hesap kodu", "muhasebe kodu", "hesap no"],
    "tax_id": ["vergi numarası", "vergi no", "vkn", "tckn", "vkn/tckn", "vergi kimlik"],
    "company": ["şirket", "firma", "kurum"],
    "date": ["kayıt tarihi", "işlem tarihi", "fiş tarihi", "tarih"],
    "doc_date": ["belge tarihi", "fatura tarihi", "evrak tarihi"],
    "voucher": ["fiş numarası", "fiş no", "yevmiye no", "mahsup no"],
    "document": ["belge numarası", "belge no", "fatura no", "evrak no"],
    "debit": ["borç", "borç tutarı"],
    "credit": ["alacak", "alacak tutarı"],
    "balance": ["bakiye", "son bakiye", "kalan bakiye"],
    "amount": ["işlem tutarı", "tutar", "net tutar"],
    "currency": ["para birimi", "döviz", "pb", "döviz türü"],
    "status": ["işlem durumu", "durum", "statü"],
    "description": ["açıklama", "izahat", "not"],
    "sequence": ["kayıt sırası", "sıra", "sıra no"],
    "opening": ["devir kaydı", "devir", "açılış"],
    "unit": ["birim", "departman", "bölüm"],
    "assignee": ["mevcut sorumlu", "sorumlu", "atanan"],
}


def fmt_kurus(value, currency=""):
    if value is None:
        return "—"
    sign = "-" if value < 0 else ""
    whole, cents = divmod(abs(value), 100)
    txt = f"{sign}{whole:,}".replace(",", ".") + f",{cents:02d}"
    return f"{txt} {currency}".strip() if currency else txt


def loose_doc(value):
    return re.sub(r"[^a-z0-9]", "", norm(value))


def _row_doc(row):
    v = row["values"]
    return str(v.get("document") or v.get("voucher") or "").strip()


def _is_transposition(a_val, b_val):
    diff = abs(a_val - b_val)
    if diff == 0 or diff % 9 != 0:
        return False
    sa, sb = str(abs(a_val)), str(abs(b_val))
    if len(sa) != len(sb):
        return False
    diffs = [(i, sa[i], sb[i]) for i in range(len(sa)) if sa[i] != sb[i]]
    return len(diffs) == 2 and diffs[0][1] == diffs[1][2] and diffs[0][2] == diffs[1][1]


def _has_keyword(row, keywords):
    v = row["values"]
    blob = norm(f"{v.get('description', '')} {v.get('document', '')} {v.get('voucher', '')}")
    return any(k in blob for k in keywords)


def _signed_value(row, src, spec):
    return value_for(row["values"], src, spec)


def _date_diff_days(d1, d2):
    try:
        return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days)
    except (TypeError, ValueError):
        return 9999


def _make_hypothesis(
    htype,
    confidence,
    rows_a,
    rows_b,
    impact,
    summary,
    documents=None,
    is_suggestion_only=False,
    extra=None,
):
    item = {
        "type": htype,
        "label": HYPOTHESIS_LABELS.get(htype, htype),
        "confidence": confidence,
        "rows_a": sorted(set(rows_a)),
        "rows_b": sorted(set(rows_b)),
        "documents": sorted({d for d in (documents or []) if d}),
        "impact": impact,
        "summary": summary,
        "disclaimer": COMBINATION_NOTE if is_suggestion_only else DISCLAIMER,
        "is_suggestion_only": is_suggestion_only,
    }
    if extra:
        item.update(extra)
    return item


def _rows_for_token(src, spec, aliases, token, include_out_of_period=False, currency=None, other_currency=False):
    if not src:
        return []
    out = []
    date_field = src["spec"]["date_field"]
    kind = src["spec"]["kind"]
    for r in src["rows"]:
        v = r["values"]
        if kind == "movement" and spec["opening"] == "exclude":
            op = norm(v.get("opening"))
            if op in {"evet", "devir", "açılış", "1", "yes"}:
                continue
        if "company" in src["mapping"] and norm(v.get("company")) != norm(spec["company"]):
            continue
        tok = identity(v, spec["group"])
        tok = aliases.get(tok, tok)
        if tok != token:
            continue
        in_period = spec["start"] <= v[date_field] <= spec["end"]
        if not include_out_of_period and not in_period:
            continue
        if include_out_of_period and in_period:
            continue
        if currency is not None:
            if other_currency and v["currency"] == currency:
                continue
            if not other_currency and v["currency"] != currency:
                continue
        out.append(r)
    return out


def explain_difference(state, run, finding):
    """Deterministically explain why a reconciliation finding has a difference (or hidden row difference)."""
    spec = run["spec"]
    src_a = state["sources"].get(run["a"])
    src_b = state["sources"].get(run["b"]) if run.get("b") else None
    aliases = run.get("aliases") or {}
    cur = finding["currency"]
    delta = finding["delta"]
    token = finding["token"]

    if not src_b:
        return {
            "finding_id": finding["id"],
            "delta": delta,
            "explained_amount": 0,
            "unexplained_amount": delta or 0,
            "primary_type": "aciklanamiyor" if delta else "",
            "primary_label": HYPOTHESIS_LABELS["aciklanamiyor"] if delta else "Tek kaynak",
            "hypotheses": [],
            "currency": cur,
        }

    idx_a = set(finding.get("used_a") or finding.get("rows_a") or [])
    idx_b = set(finding.get("used_b") or finding.get("rows_b") or [])
    rows_a = [r for r in src_a["rows"] if r["number"] in idx_a]
    rows_b = [r for r in src_b["rows"] if r["number"] in idx_b]

    hypotheses = []
    consumed_a = set()
    consumed_b = set()

    # 1. Check different currency tag when finding is ONLY_A, ONLY_B, or cross-currency SCOPE
    if finding["result"] in (ONLY_A, ONLY_B) or (finding["result"] == "Kapsam karşılaştırılamıyor" and (bool(rows_a) != bool(rows_b))):
        side = "a" if rows_a and not rows_b else "b"
        other_src = src_b if side == "a" else src_a
        own_val = finding["a"] if side == "a" else finding["b"]
        other_cur_rows = _rows_for_token(
            other_src, spec, aliases, token, include_out_of_period=False, currency=cur, other_currency=True
        )
        by_cur = defaultdict(list)
        for r in other_cur_rows:
            by_cur[r["values"]["currency"]].append(r)
        for o_cur, o_rows in by_cur.items():
            o_sum = sum(_signed_value(r, other_src, spec) for r in o_rows)
            conf = "yüksek" if o_sum == own_val else "orta"
            ra = [r["number"] for r in rows_a] if side == "a" else [r["number"] for r in o_rows]
            rb = [r["number"] for r in o_rows] if side == "a" else [r["number"] for r in rows_b]
            summary = (
                f"Aynı cari ({token}) karşı kaynakta {o_cur} para birimiyle kayıtlı "
                f"(A/B toplamı: {fmt_kurus(own_val, cur)} vs {fmt_kurus(o_sum, o_cur)})."
            )
            hypotheses.append(
                _make_hypothesis(
                    "farkli_para_birimi",
                    conf,
                    ra,
                    rb,
                    own_val if side == "a" else -(own_val or 0),
                    summary,
                    documents=[_row_doc(r) for r in (rows_a or rows_b)][:5],
                    extra={"other_currency": o_cur, "other_total": o_sum},
                )
            )
            if side == "a":
                consumed_a.update(r["number"] for r in rows_a)
            else:
                consumed_b.update(r["number"] for r in rows_b)

    # 2. Group remaining A and B rows by loose document number
    by_doc_a = defaultdict(list)
    by_doc_b = defaultdict(list)
    no_doc_a, no_doc_b = [], []

    for r in rows_a:
        if r["number"] in consumed_a:
            continue
        ld = loose_doc(_row_doc(r))
        if ld:
            by_doc_a[ld].append(r)
        else:
            no_doc_a.append(r)
    for r in rows_b:
        if r["number"] in consumed_b:
            continue
        ld = loose_doc(_row_doc(r))
        if ld:
            by_doc_b[ld].append(r)
        else:
            no_doc_b.append(r)

    # 2a. Documents present on BOTH sides
    format_diff_docs = []
    for ld in sorted(set(by_doc_a) & set(by_doc_b)):
        la, lb = by_doc_a[ld], by_doc_b[ld]
        va_list = [_signed_value(r, src_a, spec) for r in la]
        vb_list = [_signed_value(r, src_b, spec) for r in lb]
        sum_a, sum_b = sum(va_list), sum(vb_list)
        docs = [_row_doc(r) for r in la + lb]
        strict_a = {norm(_row_doc(r)) for r in la}
        strict_b = {norm(_row_doc(r)) for r in lb}

        # Duplicate check (more copies on one side with same individual amount)
        if len(la) != len(lb) and (
            (len(la) > len(lb) and len(set(va_list)) == 1 and va_list[0] in vb_list)
            or (len(lb) > len(la) and len(set(vb_list)) == 1 and vb_list[0] in va_list)
        ):
            side_lbl = "A" if len(la) > len(lb) else "B"
            hypotheses.append(
                _make_hypothesis(
                    "mukerrer",
                    "yüksek",
                    [r["number"] for r in la],
                    [r["number"] for r in lb],
                    sum_a - sum_b,
                    f"Belge {docs[0]} {side_lbl} kaynağında {max(len(la), len(lb))} kez kayıtlı "
                    f"(A: {fmt_kurus(sum_a, cur)}, B: {fmt_kurus(sum_b, cur)}, etki: {fmt_kurus(sum_a - sum_b, cur)}).",
                    documents=docs,
                )
            )
            consumed_a.update(r["number"] for r in la)
            consumed_b.update(r["number"] for r in lb)
            continue

        # Exact match (check if format differed)
        if sum_a == sum_b:
            if strict_a != strict_b:
                format_diff_docs.append((la, lb, docs))
            consumed_a.update(r["number"] for r in la)
            consumed_b.update(r["number"] for r in lb)
            continue

        # Reversed sign (A == -B, non-zero)
        if sum_a != 0 and sum_a == -sum_b:
            hypotheses.append(
                _make_hypothesis(
                    "ters_isaret",
                    "yüksek",
                    [r["number"] for r in la],
                    [r["number"] for r in lb],
                    sum_a - sum_b,
                    f"Belge {docs[0]} iki kaynakta ters işaretli (A: {fmt_kurus(sum_a, cur)}, "
                    f"B: {fmt_kurus(sum_b, cur)}, etki: {fmt_kurus(sum_a - sum_b, cur)}).",
                    documents=docs,
                )
            )
            consumed_a.update(r["number"] for r in la)
            consumed_b.update(r["number"] for r in lb)
            continue

        # Different amount (same document), check digit transposition
        transposed = _is_transposition(sum_a, sum_b)
        extra_note = " (iki basamak yer değiştirmiş olabilir; fark 9'un katı)" if transposed else ""
        hypotheses.append(
            _make_hypothesis(
                "farkli_tutar",
                "yüksek",
                [r["number"] for r in la],
                [r["number"] for r in lb],
                sum_a - sum_b,
                f"Belge {docs[0]} iki kaynakta farklı tutarlı: A {fmt_kurus(sum_a, cur)} vs "
                f"B {fmt_kurus(sum_b, cur)} (fark: {fmt_kurus(sum_a - sum_b, cur)}){extra_note}.",
                documents=docs,
                extra={"digit_transposition": transposed},
            )
        )
        consumed_a.update(r["number"] for r in la)
        consumed_b.update(r["number"] for r in lb)

    if format_diff_docs and not hypotheses and (delta == 0 or delta is None):
        all_a = [r["number"] for la, _, _ in format_diff_docs for r in la]
        all_b = [r["number"] for _, lb, _ in format_diff_docs for r in lb]
        all_docs = [d for _, _, docs in format_diff_docs for d in docs][:6]
        hypotheses.append(
            _make_hypothesis(
                "belge_no_bicimi",
                "yüksek",
                all_a,
                all_b,
                0,
                f"{len(format_diff_docs)} belgede tire/boşluk biçim farkı var; tutarlar birebir eşleşiyor.",
                documents=all_docs,
            )
        )

    # Collect still-unmatched rows
    rem_a = [r for r in rows_a if r["number"] not in consumed_a]
    rem_b = [r for r in rows_b if r["number"] not in consumed_b]

    # 3. Check period shift (dönem kayması / yoldaki kayıt) against out-of-period rows of the OTHER source
    out_b = _rows_for_token(src_b, spec, aliases, token, include_out_of_period=True, currency=cur)
    out_a = _rows_for_token(src_a, spec, aliases, token, include_out_of_period=True, currency=cur)
    date_field_a = src_a["spec"]["date_field"]
    date_field_b = src_b["spec"]["date_field"]

    used_out_b = set()
    for ra in list(rem_a):
        va = _signed_value(ra, src_a, spec)
        lda = loose_doc(_row_doc(ra))
        match_ob = None
        for ob in out_b:
            if ob["number"] in used_out_b:
                continue
            vb = _signed_value(ob, src_b, spec)
            ldb = loose_doc(_row_doc(ob))
            days = _date_diff_days(ra["values"][date_field_a], ob["values"][date_field_b])
            if days <= 45 and va == vb and ((lda and lda == ldb) or days <= 15):
                match_ob = ob
                break
        if match_ob:
            used_out_b.add(match_ob["number"])
            consumed_a.add(ra["number"])
            rem_a.remove(ra)
            conf = "yüksek" if lda and lda == loose_doc(_row_doc(match_ob)) else "orta"
            hypotheses.append(
                _make_hypothesis(
                    "donem_kaymasi",
                    conf,
                    [ra["number"]],
                    [match_ob["number"]],
                    va,
                    f"Belge {_row_doc(ra) or '—'} A'da {ra['values'][date_field_a]}, B'de dönem dışı "
                    f"{match_ob['values'][date_field_b]} tarihinde kayıtlı (tutar: {fmt_kurus(va, cur)}).",
                    documents=[_row_doc(ra), _row_doc(match_ob)],
                )
            )

    used_out_a = set()
    for rb in list(rem_b):
        vb = _signed_value(rb, src_b, spec)
        ldb = loose_doc(_row_doc(rb))
        match_oa = None
        for oa in out_a:
            if oa["number"] in used_out_a:
                continue
            va = _signed_value(oa, src_a, spec)
            lda = loose_doc(_row_doc(oa))
            days = _date_diff_days(rb["values"][date_field_b], oa["values"][date_field_a])
            if days <= 45 and va == vb and ((ldb and ldb == lda) or days <= 15):
                match_oa = oa
                break
        if match_oa:
            used_out_a.add(match_oa["number"])
            consumed_b.add(rb["number"])
            rem_b.remove(rb)
            conf = "yüksek" if ldb and ldb == loose_doc(_row_doc(match_oa)) else "orta"
            hypotheses.append(
                _make_hypothesis(
                    "donem_kaymasi",
                    conf,
                    [match_oa["number"]],
                    [rb["number"]],
                    -vb,
                    f"Belge {_row_doc(rb) or '—'} B'de {rb['values'][date_field_b]}, A'da dönem dışı "
                    f"{match_oa['values'][date_field_a]} tarihinde kayıtlı (tutar: {fmt_kurus(vb, cur)}).",
                    documents=[_row_doc(rb), _row_doc(match_oa)],
                )
            )

    # 4. Check return/cancellation pairs (iade / iptal çifti) on same side summing to 0
    def find_cancel_pairs(rem_rows, src, side):
        paired = set()
        for i, r1 in enumerate(rem_rows):
            if r1["number"] in paired:
                continue
            v1 = _signed_value(r1, src, spec)
            if v1 == 0:
                continue
            for r2 in rem_rows[i + 1 :]:
                if r2["number"] in paired:
                    continue
                v2 = _signed_value(r2, src, spec)
                if v1 + v2 == 0:
                    kw = _has_keyword(r1, RETURN_KEYWORDS) or _has_keyword(r2, RETURN_KEYWORDS)
                    conf = "yüksek" if kw else "orta"
                    paired.add(r1["number"])
                    paired.add(r2["number"])
                    hypotheses.append(
                        _make_hypothesis(
                            "iade_iptal_cifti",
                            conf,
                            [r1["number"], r2["number"]] if side == "a" else [],
                            [r1["number"], r2["number"]] if side == "b" else [],
                            0,
                            f"{side.upper()} kaynağında birbirini sıfırlayan belge çifti: "
                            f"{_row_doc(r1) or '—'} ({fmt_kurus(v1, cur)}) ve {_row_doc(r2) or '—'} ({fmt_kurus(v2, cur)}).",
                            documents=[_row_doc(r1), _row_doc(r2)],
                        )
                    )
                    break
        return [r for r in rem_rows if r["number"] not in paired]

    rem_a = find_cancel_pairs(rem_a, src_a, "a")
    rem_b = find_cancel_pairs(rem_b, src_b, "b")

    # 5. Check duplicate within single side among remaining rows
    for side, rem_rows, src in (("a", rem_a, src_a), ("b", rem_b, src_b)):
        seen_docs = defaultdict(list)
        for r in rem_rows:
            ld = loose_doc(_row_doc(r))
            if ld:
                seen_docs[ld].append(r)
        for ld, dup_rows in seen_docs.items():
            if len(dup_rows) > 1:
                vals = [_signed_value(r, src, spec) for r in dup_rows]
                if len(set(vals)) == 1:
                    impact = sum(vals) if side == "a" else -sum(vals)
                    hypotheses.append(
                        _make_hypothesis(
                            "mukerrer",
                            "orta",
                            [r["number"] for r in dup_rows] if side == "a" else [],
                            [r["number"] for r in dup_rows] if side == "b" else [],
                            impact,
                            f"{side.upper()} kaynağında {_row_doc(dup_rows[0])} belgesi {len(dup_rows)} kez geçiyor.",
                            documents=[_row_doc(dup_rows[0])],
                        )
                    )
                    if side == "a":
                        rem_a = [r for r in rem_a if r not in dup_rows]
                    else:
                        rem_b = [r for r in rem_b if r not in dup_rows]

    # 6. Check 2-3 row combination explaining exact remaining delta BEFORE breaking into individual single-side items
    current_explained = sum(h["impact"] for h in hypotheses if not h["is_suggestion_only"])
    remaining_delta = (delta or 0) - current_explained

    pool = [("a", r, _signed_value(r, src_a, spec)) for r in rem_a] + [
        ("b", r, -_signed_value(r, src_b, spec)) for r in rem_b
    ]
    combo_used = set()
    if remaining_delta != 0 and 2 <= len(pool) <= 25:
        found_combo = None
        for size in (2, 3):
            for subset in combinations(pool, size):
                if sum(item[2] for item in subset) == remaining_delta:
                    found_combo = subset
                    break
            if found_combo:
                break
        if found_combo:
            ra_nums = [r["number"] for s, r, _ in found_combo if s == "a"]
            rb_nums = [r["number"] for s, r, _ in found_combo if s == "b"]
            docs = [_row_doc(r) for _, r, _ in found_combo]
            desc_parts = [f"{s.upper()}:{_row_doc(r) or r['number']} ({fmt_kurus(imp, cur)})" for s, r, imp in found_combo]
            hypotheses.append(
                _make_hypothesis(
                    "kombinasyon",
                    "orta" if len(found_combo) == 2 else "düşük",
                    ra_nums,
                    rb_nums,
                    remaining_delta,
                    f"{len(found_combo)} satırlık olası kombinasyon farkı tam karşılıyor: " + " + ".join(desc_parts),
                    documents=docs,
                    is_suggestion_only=True,
                )
            )
            combo_used = {(s, r["number"]) for s, r, _ in found_combo}

    # 7. Remaining single-side rows -> tek_taraf_a / tek_taraf_b OR aciklanamiyor (if adjustment/no-doc)
    for side, r, imp in pool:
        if (side, r["number"]) in combo_used:
            continue
        doc = _row_doc(r)
        if not doc or _has_keyword(r, ADJUSTMENT_KEYWORDS):
            hypotheses.append(
                _make_hypothesis(
                    "aciklanamiyor",
                    "düşük",
                    [r["number"]] if side == "a" else [],
                    [r["number"]] if side == "b" else [],
                    imp,
                    f"{side.upper()} kaynağında karşılığı bulunmayan düzeltme/belgesiz satır "
                    f"({doc or 'belge yok'}, {fmt_kurus(imp, cur)}).",
                    documents=[doc] if doc else [],
                )
            )
        else:
            htype = "tek_taraf_a" if side == "a" else "tek_taraf_b"
            hypotheses.append(
                _make_hypothesis(
                    htype,
                    "yüksek",
                    [r["number"]] if side == "a" else [],
                    [r["number"]] if side == "b" else [],
                    imp,
                    f"Belge {doc} yalnızca {side.upper()} kaynağında mevcut (etki: {fmt_kurus(imp, cur)}).",
                    documents=[doc],
                )
            )

    # 8. Compute explained vs unexplained amounts
    # Note: 'kombinasyon' is suggestion-only ("olası", no auto-match), and 'aciklanamiyor' is unexplained.
    explained_sum = sum(
        h["impact"]
        for h in hypotheses
        if h["type"] not in ("aciklanamiyor", "kombinasyon") and not h["is_suggestion_only"]
    )
    if delta is None:
        # Cross-currency or quality/scope issue
        if any(h["type"] == "farkli_para_birimi" for h in hypotheses):
            unexplained_amount = 0
        else:
            unexplained_amount = finding.get("a") or finding.get("b") or 0
            if not hypotheses:
                hypotheses.append(
                    _make_hypothesis(
                        "aciklanamiyor",
                        "düşük",
                        [r["number"] for r in rows_a],
                        [r["number"] for r in rows_b],
                        unexplained_amount,
                        finding.get("reason") or "Fark otomatik olarak açıklanamadı.",
                    )
                )
    else:
        unexplained_amount = delta - explained_sum
        if unexplained_amount != 0 and not any(h["type"] in ("aciklanamiyor", "kombinasyon") for h in hypotheses):
            hypotheses.append(
                _make_hypothesis(
                    "aciklanamiyor",
                    "düşük",
                    [r["number"] for r in rows_a],
                    [r["number"] for r in rows_b],
                    unexplained_amount,
                    f"Kalan {fmt_kurus(unexplained_amount, cur)} fark deterministik kurallarla açıklanamadı.",
                )
            )

    # Rank hypotheses: high confidence first, then larger absolute impact
    conf_order = {"yüksek": 0, "orta": 1, "düşük": 2}
    hypotheses.sort(key=lambda h: (1 if h["type"] == "aciklanamiyor" else 0, conf_order.get(h["confidence"], 3), -abs(h["impact"])))

    primary = hypotheses[0] if hypotheses else None
    return {
        "finding_id": finding["id"],
        "delta": delta,
        "explained_amount": explained_sum,
        "unexplained_amount": unexplained_amount,
        "primary_type": primary["type"] if primary else "",
        "primary_label": primary["label"] if primary else ("Eşleşti" if finding["result"] == MATCH else "—"),
        "primary_confidence": primary["confidence"] if primary else "",
        "hypotheses": hypotheses,
        "currency": cur,
    }


def explain_run(state, run):
    """Run explain_difference for all findings in a run, returning map + currency totals."""
    by_id = {}
    totals = defaultdict(lambda: {"delta_abs": 0, "explained_abs": 0, "unexplained_abs": 0, "findings": 0, "unexplained_count": 0})
    for row in run["results"]:
        exp = explain_difference(state, run, row)
        by_id[row["id"]] = exp
        if row["result"] not in (MATCH, SINGLE):
            t = totals[row["currency"]]
            t["findings"] += 1
            d_abs = abs(row["delta"] or 0)
            u_abs = abs(exp["unexplained_amount"] or 0)
            e_abs = max(0, d_abs - u_abs) if row["delta"] is not None else (abs(exp["explained_amount"] or 0))
            t["delta_abs"] += d_abs
            t["explained_abs"] += e_abs
            t["unexplained_abs"] += u_abs
            if u_abs > 0 or exp["primary_type"] == "aciklanamiyor":
                t["unexplained_count"] += 1
    return {"by_id": by_id, "totals": dict(totals)}


def period_rollover(state, run_id):
    """Compare a run against the immediately preceding run for the same company, plus detect 2+ period recurring issues."""
    runs = list(state["runs"].values())
    current = state["runs"].get(run_id)
    if not current:
        raise ValueError("Kontrol çalıştırması bulunamadı.")
    company = norm(current["spec"]["company"])
    company_runs = [r for r in runs if norm(r["spec"]["company"]) == company]
    idx = next((i for i, r in enumerate(company_runs) if r["id"] == run_id), -1)
    prior = company_runs[idx - 1] if idx > 0 else None

    cur_exp = explain_run(state, current)["by_id"]

    closed, partially_closed, still_open, new_findings = [], [], [], []
    if prior:
        prev_exp = explain_run(state, prior)["by_id"]
        prev_open = {
            (r["token"], r["currency"]): r
            for r in prior["results"]
            if r["result"] not in (MATCH, SINGLE)
        }
        cur_by_key = {(r["token"], r["currency"]): r for r in current["results"]}

        for key_pair, prev_row in prev_open.items():
            cur_row = cur_by_key.get(key_pair)
            prev_reason = prev_exp.get(prev_row["id"], {}).get("primary_label", "")
            if cur_row and cur_row["result"] == MATCH and cur_row["delta"] == 0:
                closed.append({
                    "token": prev_row["token"], "title": prev_row["title"], "currency": prev_row["currency"],
                    "previous_period": prev_row["period"], "current_period": cur_row["period"],
                    "previous_delta": prev_row["delta"], "current_delta": 0,
                    "previous_reason": prev_reason, "finding_id": cur_row["id"],
                })
            elif cur_row and cur_row["result"] not in (MATCH, SINGLE):
                cur_reason = cur_exp.get(cur_row["id"], {}).get("primary_label", "")
                p_abs = abs(prev_row["delta"] or 0)
                c_abs = abs(cur_row["delta"] or 0)
                item = {
                    "token": cur_row["token"], "title": cur_row["title"], "currency": cur_row["currency"],
                    "previous_period": prev_row["period"], "current_period": cur_row["period"],
                    "previous_delta": prev_row["delta"], "current_delta": cur_row["delta"],
                    "previous_reason": prev_reason, "current_reason": cur_reason, "finding_id": cur_row["id"],
                }
                if prev_row["delta"] is not None and cur_row["delta"] is not None and 0 < c_abs < p_abs:
                    partially_closed.append(item)
                else:
                    still_open.append(item)
            else:
                still_open.append({
                    "token": prev_row["token"], "title": prev_row["title"], "currency": prev_row["currency"],
                    "previous_period": prev_row["period"], "current_period": current["spec"]["end"],
                    "previous_delta": prev_row["delta"], "current_delta": None,
                    "previous_reason": prev_reason, "current_reason": "Yeni dönemde cari görünmüyor", "finding_id": prev_row["id"],
                })

        for key_pair, cur_row in cur_by_key.items():
            if cur_row["result"] not in (MATCH, SINGLE) and key_pair not in prev_open:
                new_findings.append({
                    "token": cur_row["token"], "title": cur_row["title"], "currency": cur_row["currency"],
                    "current_period": cur_row["period"], "current_delta": cur_row["delta"],
                    "current_reason": cur_exp.get(cur_row["id"], {}).get("primary_label", ""),
                    "finding_id": cur_row["id"],
                })
    else:
        for cur_row in current["results"]:
            if cur_row["result"] not in (MATCH, SINGLE):
                new_findings.append({
                    "token": cur_row["token"], "title": cur_row["title"], "currency": cur_row["currency"],
                    "current_period": cur_row["period"], "current_delta": cur_row["delta"],
                    "current_reason": cur_exp.get(cur_row["id"], {}).get("primary_label", ""),
                    "finding_id": cur_row["id"],
                })

    # Recurring counterparties: same token + same primary_type across 2+ distinct periods
    history = defaultdict(list)
    for r in company_runs:
        exps = explain_run(state, r)["by_id"]
        for row in r["results"]:
            if row["result"] in (MATCH, SINGLE):
                continue
            exp = exps.get(row["id"], {})
            ptype = exp.get("primary_type") or row["result"]
            history[(row["token"], ptype)].append({
                "period": row["period"], "run_id": r["id"], "title": row["title"],
                "currency": row["currency"], "delta": row["delta"],
                "label": exp.get("primary_label") or row["result"],
            })

    recurring_parties = []
    for (token, ptype), entries in history.items():
        periods = sorted({e["period"] for e in entries})
        if len(periods) >= 2:
            latest = entries[-1]
            recurring_parties.append({
                "token": token,
                "title": latest["title"],
                "primary_type": ptype,
                "primary_label": latest["label"],
                "period_count": len(periods),
                "periods": periods,
                "currency": latest["currency"],
                "latest_delta": latest["delta"],
            })
    recurring_parties.sort(key=lambda x: (-x["period_count"], x["token"]))

    return {
        "run_id": run_id,
        "prior_run_id": prior["id"] if prior else None,
        "prior_period": f"{prior['spec']['start']} – {prior['spec']['end']}" if prior else None,
        "current_period": f"{current['spec']['start']} – {current['spec']['end']}",
        "closed": closed,
        "partially_closed": partially_closed,
        "still_open": still_open,
        "new_findings": new_findings,
        "recurring_parties": recurring_parties,
    }


def unexplained_report(state, body=None):
    """Build period & counterparty report of unexplained differences with mandatory CPA advisory."""
    body = body or {}
    run_id = body.get("run")
    if run_id:
        runs = [state["runs"][run_id]] if run_id in state["runs"] else []
    else:
        runs = list(state["runs"].values())[-1:] if state["runs"] else []

    today = date.today()
    items = []
    totals = defaultdict(lambda: {"count": 0, "unexplained_abs": 0, "unexplained_net": 0})
    for run in runs:
        exps = explain_run(state, run)["by_id"]
        for row in run["results"]:
            if row["result"] in (MATCH, SINGLE):
                continue
            exp = exps[row["id"]]
            unexp = exp["unexplained_amount"] or 0
            if unexp == 0 and exp["primary_type"] != "aciklanamiyor":
                continue
            track = state["follow"].get(row["id"], {})
            status = track.get("status", STATUSES[0])
            if status == STATUSES[-1]:
                continue
            try:
                age_days = max(0, (today - date.fromisoformat(row["period"])).days)
            except ValueError:
                age_days = 0
            items.append({
                "run_id": run["id"],
                "finding_id": row["id"],
                "company": run["spec"]["company"],
                "period": row["period"],
                "token": row["token"],
                "title": row["title"],
                "currency": row["currency"],
                "total_delta": row["delta"],
                "explained_amount": exp["explained_amount"],
                "unexplained_amount": unexp,
                "age_days": age_days,
                "owner": track.get("owner") or "Atanmadı",
                "status": status,
                "primary_label": exp["primary_label"],
            })
            t = totals[row["currency"]]
            t["count"] += 1
            t["unexplained_abs"] += abs(unexp)
            t["unexplained_net"] += unexp

    items.sort(key=lambda x: (-abs(x["unexplained_amount"]), -x["age_days"], x["token"]))
    return {
        "generated_at": now(),
        "advisory": UNEXPLAINED_ADVISORY,
        "items": items,
        "totals": [{"currency": c, **v} for c, v in sorted(totals.items())],
    }


def unexplained_xlsx(data):
    """Export unexplained differences report to Excel with mandatory advisory."""
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Açıklanamayan Farklar")
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        title_fmt = book.add_format({"bold": True, "font_size": 13, "font_color": "#143145"})
        warn_fmt = book.add_format({
            "bold": True, "bg_color": "#FFF3CD", "font_color": "#7C2D12",
            "border": 1, "text_wrap": True, "valign": "vcenter"
        })
        head_fmt = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF", "valign": "vcenter"})
        num_fmt = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00)"})
        dt_fmt = book.add_format({"num_format": "dd.mm.yyyy"})
        txt_fmt = book.add_format({"text_wrap": True, "valign": "top"})

        ws.write_string(0, 0, "Açıklanamayan Mutabakat Farkları Raporu", title_fmt)
        ws.write_string(1, 0, f"Hazırlama tarihi: {data['generated_at']}")
        ws.merge_range(2, 0, 2, 9, data["advisory"], warn_fmt)
        ws.set_row(2, 32)

        headers = [
            "Şirket", "Dönem", "Cari kodu", "Unvan", "Para birimi",
            "Toplam fark", "Açıklanan tutar", "Açıklanamayan tutar", "Yaş (gün)", "Sorumlu", "Durum", "Not"
        ]
        ws.write_row(4, 0, headers, head_fmt)
        ws.set_row(4, 26)
        ws.freeze_panes(5, 0)
        ws.repeat_rows(4, 4)

        widths = [18, 12, 14, 28, 11, 16, 16, 18, 11, 16, 22, 28]
        for idx, w in enumerate(widths):
            ws.set_column(idx, idx, w)

        row_idx = 5
        for item in data["items"]:
            ws.write_string(row_idx, 0, str(item["company"]), txt_fmt)
            try:
                ws.write_datetime(row_idx, 1, date.fromisoformat(item["period"]), dt_fmt)
            except ValueError:
                ws.write_string(row_idx, 1, str(item["period"]), txt_fmt)
            ws.write_string(row_idx, 2, str(item["token"]), txt_fmt)
            ws.write_string(row_idx, 3, str(item["title"]), txt_fmt)
            ws.write_string(row_idx, 4, str(item["currency"]), txt_fmt)
            if item["total_delta"] is not None:
                ws.write_number(row_idx, 5, item["total_delta"] / 100, num_fmt)
            ws.write_number(row_idx, 6, (item["explained_amount"] or 0) / 100, num_fmt)
            ws.write_number(row_idx, 7, (item["unexplained_amount"] or 0) / 100, num_fmt)
            ws.write_number(row_idx, 8, int(item["age_days"]))
            ws.write_string(row_idx, 9, str(item["owner"]), txt_fmt)
            ws.write_string(row_idx, 10, str(item["status"]), txt_fmt)
            ws.write_string(row_idx, 11, str(item["primary_label"]), txt_fmt)
            row_idx += 1

        if data["items"]:
            ws.autofilter(4, 0, row_idx - 1, len(headers) - 1)

        row_idx += 2
        ws.write_row(row_idx, 0, ["Para birimi", "Bulgu sayısı", "Mutlak açıklanamayan toplam", "Net açıklanamayan toplam"], head_fmt)
        row_idx += 1
        for t in data["totals"]:
            ws.write_string(row_idx, 0, t["currency"])
            ws.write_number(row_idx, 1, t["count"])
            ws.write_number(row_idx, 2, t["unexplained_abs"] / 100, num_fmt)
            ws.write_number(row_idx, 3, t["unexplained_net"] / 100, num_fmt)
            row_idx += 1
    return buf.getvalue()


def guess_mapping(header):
    """Deterministically guess column-to-field mapping from header names."""
    used = set()
    mapping = {}
    norm_headers = [norm(h) for h in header]
    for field_key, label in FIELDS.items():
        target = norm(label)
        idx = next((i for i, h in enumerate(norm_headers) if i not in used and h == target), -1)
        if idx < 0:
            aliases = FIELD_ALIASES.get(field_key, [])
            idx = next(
                (i for i, h in enumerate(norm_headers) if i not in used and any(h == a or a in h for a in aliases)),
                -1,
            )
        if idx >= 0:
            mapping[field_key] = idx
            used.add(idx)
    return mapping


def _infer_file_profile(state, file_payload):
    name, heading, pages, sheet, header, rows, digest, meta = read_payload(
        {**file_payload, "heading": int(file_payload.get("heading", 1))}
    )
    mapping = guess_mapping(header)
    if "debit" in mapping and "credit" in mapping:
        kind, measure = "movement", "net"
    elif "amount" in mapping:
        kind, measure = "movement", "amount"
    elif "balance" in mapping:
        kind, measure = "snapshot", "balance"
    else:
        kind, measure = "movement", "net"
    date_field = "date" if "date" in mapping else ("doc_date" if "doc_date" in mapping else "date")

    companies = Counter()
    months = Counter()
    dates_by_month = defaultdict(list)
    has_opening_yes = False
    currencies = Counter()
    similar = [s["name"] for s in state["sources"].values() if s["digest"] == digest and s["sheet"] == sheet]

    for _, row, _ in rows[:5000]:
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if "company" in mapping and mapping["company"] < len(row):
            c = str(row[mapping["company"]] or "").strip()
            if c:
                companies[c] += 1
        if date_field in mapping and mapping[date_field] < len(row):
            try:
                d = day(row[mapping[date_field]])
                ym = d[:7]
                months[ym] += 1
                dates_by_month[ym].append(d)
            except ValueError:
                pass
        if "opening" in mapping and mapping["opening"] < len(row):
            if norm(row[mapping["opening"]]) in {"evet", "devir", "açılış", "1", "yes"}:
                has_opening_yes = True
        if "currency" in mapping and mapping["currency"] < len(row):
            cur = str(row[mapping["currency"]] or "").strip().upper()
            cur = {"TL": "TRY", "₺": "TRY", "$": "USD", "€": "EUR"}.get(cur, cur)
            if cur:
                currencies[cur] += 1

    sample_rows = [
        {"number": n, "raw": [str(v) if v is not None else "" for v in r]}
        for n, r, _ in rows[:5]
    ]
    return {
        "name": name,
        "sheet": sheet,
        "pages": pages,
        "heading": heading,
        "header": header,
        "meta": meta,
        "row_count": len(rows),
        "sample_rows": sample_rows,
        "duplicates": similar,
        "digest": digest,
        "mapping": mapping,
        "spec": {"kind": kind, "measure": measure, "date_field": date_field},
        "companies": companies,
        "months": months,
        "dates_by_month": dates_by_month,
        "has_opening_yes": has_opening_yes,
        "currencies": sorted(currencies),
    }


def quick_inspect(state, body):
    """Infer mapping and reconciliation scope from two uploaded files without silently finalizing missing facts."""
    if not body.get("file_a") or not body.get("file_b"):
        raise ValueError("Hızlı mutabakat için A ve B kaynak dosyalarını seçin.")
    prof_a = _infer_file_profile(state, body["file_a"])
    prof_b = _infer_file_profile(state, body["file_b"])

    companies = prof_a["companies"] + prof_b["companies"]
    company = companies.most_common(1)[0][0] if companies else ""
    missing_confirmations = []
    if not company:
        missing_confirmations.append("Şirket bilgisi dosyalarda bulunamadı; çalıştırmadan önce şirket adını girip onaylayın.")
    if not prof_a["currencies"] or not prof_b["currencies"]:
        missing_confirmations.append("Para birimi sütunu eksik olan kaynak var; varsayılan para birimi onaylanmadan çalışmaz.")

    months = prof_a["months"] + prof_b["months"]
    if months:
        dominant_ym = months.most_common(1)[0][0]
        y, m = map(int, dominant_ym.split("-"))
        from calendar import monthrange
        start = f"{y:04d}-{m:02d}-01"
        end = f"{y:04d}-{m:02d}-{monthrange(y, m)[1]:02d}"
    else:
        start, end = "", ""
        missing_confirmations.append("Tarih aralığı dosyalardan okunamadı; başlangıç ve bitiş tarihini girin.")

    shared = set(prof_a["mapping"]) & set(prof_b["mapping"])
    group = "account" if "account" in shared else ("tax_id" if "tax_id" in shared else "title")
    opening = "exclude" if ("opening" in shared and (prof_a["has_opening_yes"] or prof_b["has_opening_yes"])) else "none"
    same_file_warning = (prof_a["digest"] == prof_b["digest"] and prof_a["sheet"] == prof_b["sheet"])
    if same_file_warning:
        missing_confirmations.append("A ve B kaynakları aynı dosya ve sayfa görünüyor; farklı iki kaynak seçin.")

    return {
        "a": {k: v for k, v in prof_a.items() if k not in ("companies", "months", "dates_by_month")},
        "b": {k: v for k, v in prof_b.items() if k not in ("companies", "months", "dates_by_month")},
        "missing_confirmations": missing_confirmations,
        "inferred": {
            "company": company,
            "start": start,
            "end": end,
            "a_start": start,
            "a_end": end,
            "b_start": start,
            "b_end": end,
            "bucket": "month",
            "group": group,
            "sign": "debit",
            "b_perspective": "same",
            "opening": opening,
            "currency": "",
            "tolerance": "0",
            "number_format": "auto",
            "date_format": "auto",
            "tax_scope": "Ortak kapsam",
        },
        "assumptions": [
            f"Şirket: {company or '(Dosyada yok — kullanıcı girişi gerekli)'}",
            f"Dönem: {start} – {end}" if start else "Dönem: (Dosyada okunamadı)",
            f"Cari gruplama: {group}",
            f"B bakış açısı: Aynı yönlü kaynak (karşı taraf aynası ise değiştirin)",
            f"Devir kayıtları: {'hariç tutuldu' if opening == 'exclude' else 'ayrım yok'}",
        ],
    }


def quick_run(state, body):
    """Import A and B using confirmed settings, run compare, and record duration."""
    from sources import inspect as inspect_source
    from control import compare
    from tracking import summary

    inferred = body.get("inferred") or {}
    file_a = body.get("file_a")
    file_b = body.get("file_b")
    if not file_a or not file_b:
        raise ValueError("Hızlı mutabakat için A ve B dosyaları gerekli.")
    if not str(inferred.get("company") or "").strip():
        raise ValueError("Kapsam tamamlanmadı: şirket adını girip onaylayın.")
    if not inferred.get("start") or not inferred.get("end"):
        raise ValueError("Kapsam tamamlanmadı: başlangıç ve bitiş tarihini girin.")

    prof_a = body.get("profile_a") or _infer_file_profile(state, file_a)
    prof_b = body.get("profile_b") or _infer_file_profile(state, file_b)
    example = bool(body.get("example"))
    allow_partial = bool(body.get("allow_partial", True))
    fmt_opts = {
        "number_format": inferred.get("number_format", "auto"),
        "date_format": inferred.get("date_format", "auto"),
        "allow_rounding": bool(inferred.get("allow_rounding", False)),
        "default_currency": inferred.get("default_currency", ""),
    }

    imp_a = inspect_source(
        state,
        {
            **file_a,
            **prof_a["spec"],
            **fmt_opts,
            "sheet": prof_a["sheet"],
            "heading": prof_a["heading"],
            "mapping": prof_a["mapping"],
            "example": example,
            "allow_partial": allow_partial,
        },
        "import",
    )
    imp_b = inspect_source(
        state,
        {
            **file_b,
            **prof_b["spec"],
            **fmt_opts,
            "sheet": prof_b["sheet"],
            "heading": prof_b["heading"],
            "mapping": prof_b["mapping"],
            "example": example,
            "allow_partial": allow_partial,
        },
        "import",
    )

    spec_payload = {
        "company": str(inferred["company"]).strip(),
        "a": imp_a["id"],
        "b": imp_b["id"],
        "start": inferred["start"],
        "end": inferred["end"],
        "a_start": inferred.get("a_start") or inferred["start"],
        "a_end": inferred.get("a_end") or inferred["end"],
        "b_start": inferred.get("b_start") or inferred["start"],
        "b_end": inferred.get("b_end") or inferred["end"],
        "bucket": inferred.get("bucket") or "month",
        "group": inferred.get("group") or "account",
        "sign": inferred.get("sign") or "debit",
        "b_perspective": inferred.get("b_perspective") or "same",
        "currency": inferred.get("currency", ""),
        "statuses": inferred.get("statuses", ""),
        "tax_scope": inferred.get("tax_scope", "Ortak kapsam"),
        "opening": inferred.get("opening") or "none",
        "tolerance": inferred.get("tolerance", "0"),
        "confirm": True,
    }
    run = compare(state, spec_payload)
    exps = explain_run(state, run)
    elapsed_ms = body.get("elapsed_ms")
    if isinstance(elapsed_ms, (int, float)) and elapsed_ms >= 0:
        metrics = state.setdefault("metrics", {})
        fv = metrics.setdefault("first_value", [])
        fv.append({
            "at": now(),
            "run_id": run["id"],
            "elapsed_ms": int(elapsed_ms),
            "elapsed_seconds": round(elapsed_ms / 1000.0, 2),
            "company": spec_payload["company"],
            "rows_a": len(state["sources"][imp_a["id"]]["rows"]),
            "rows_b": len(state["sources"][imp_b["id"]]["rows"]),
        })
        metrics["first_value"] = fv[-50:]
    return {
        "run": summary(run),
        "explanation_totals": exps["totals"],
        "elapsed_ms": elapsed_ms,
        "duplicates": {"a": imp_a.get("duplicate", False), "b": imp_b.get("duplicate", False)},
    }

