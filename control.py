from calendar import monthrange
from collections import defaultdict
from difflib import get_close_matches
from itertools import combinations

from file_reader import day, money
from sources import GROUPS, norm
from storage import key, now

MATCH = "Eşleşti"
TOLERANCE = "Tolerans içi"
DIFF = "Tutar farkı"
SIGN_DIFF = "İşaret farkı"
ONLY_A = "Yalnız A kaynağında"
ONLY_B = "Yalnız B kaynağında"
AMBIG = "Belirsiz eşleşme"
DUPLICATE = "Olası mükerrer"
MULTI_MATCH = "Çoklu eşleşme adayı"
SEARCH_LIMITED = "Arama sınırlı"
QUALITY = "Veri kalitesi nedeniyle kontrol edilemedi"
SCOPE = "Kapsam karşılaştırılamıyor"
SINGLE = "Tek kaynak özeti"

RESULTS = [MATCH, TOLERANCE, DIFF, SIGN_DIFF, ONLY_A, ONLY_B, AMBIG, QUALITY, SCOPE, SINGLE]
STATUSES = [
    "İncelenecek",
    "Açıklama veya belge bekleniyor",
    "Düzeltme bekleniyor",
    "Açıklandı veya kapatıldı",
]
MAX_MULTI_POOL = 24
MAX_MULTI_SIZE = 3


def settings(body):
    spec = {
        k: body.get(k, "")
        for k in (
            "start",
            "end",
            "bucket",
            "group",
            "sign",
            "currency",
            "statuses",
            "tax_scope",
            "opening",
            "company",
            "confirm",
        )
    }
    spec["start"], spec["end"] = day(spec["start"]), day(spec["end"])
    if spec["start"] > spec["end"]:
        raise ValueError("Başlangıç tarihi bitişten sonra olamaz.")
    if spec["group"] not in GROUPS or spec["bucket"] not in ("month", "asof") or spec["sign"] not in ("debit", "credit"):
        raise ValueError("Gruplama, dönem ve borç/alacak yönünü seçin.")
    if spec["opening"] not in ("include", "exclude", "none"):
        raise ValueError("Devir kaydı yaklaşımını seçin.")
    b_persp = str(body.get("b_perspective") or "same").strip().lower()
    if b_persp not in ("same", "counterparty"):
        raise ValueError("B kaynağı bakış açısı 'same' veya 'counterparty' olmalı.")
    spec["b_perspective"] = b_persp
    spec["statuses"] = sorted({norm(x) for x in str(spec["statuses"]).split(",") if norm(x)})
    spec["company"] = str(spec["company"]).strip()
    spec["currency"] = str(spec["currency"]).strip().upper()
    spec["tax_scope"] = str(spec["tax_scope"]).strip()
    spec["confirm"] = bool(spec["confirm"])
    spec["coverage"] = {}
    for role in ("a", "b"):
        low, high = body.get(role + "_start"), body.get(role + "_end")
        if low and high:
            spec["coverage"][role] = [day(low), day(high)]
            if spec["coverage"][role][0] > spec["coverage"][role][1]:
                raise ValueError("Kaynak kapsamının başlangıcı bitişten sonra olamaz.")
    if not spec["company"]:
        raise ValueError("Tek şirket kapsamının adını girin.")
    spec["tolerance"] = money(body["tolerance"]) if str(body.get("tolerance", "")).strip() else 0
    if spec["tolerance"] < 0:
        raise ValueError("Tolerans negatif olamaz.")
    return spec


def identity(v, group):
    fields = ["tax_id", "account"] if group == "both" else [group]
    values = [norm(v.get(k)) for k in fields]
    return " / ".join(values) if all(values) else ""


def group_period(date, spec):
    if spec["bucket"] == "asof":
        return spec["end"]
    year, month = map(int, date[:7].split("-"))
    return min(f"{year:04}-{month:02}-{monthrange(year, month)[1]:02}", spec["end"])


def opening(value):
    label = norm(value)
    if label in {"evet", "devir", "açılış", "1", "yes"}:
        return True
    if label in {"", "hayır", "0", "no", "hareket"}:
        return False
    raise ValueError("Devir sütununda Evet/Hayır veya Devir/Hareket kullanın.")


def value_for(v, src, spec, *, role="a"):
    measure = src["spec"]["measure"]
    if measure == "net":
        amount = v["debit"] - v["credit"]
        val = amount if spec["sign"] == "debit" else -amount
    else:
        val = v[measure]
    if role == "b" and spec.get("b_perspective") == "counterparty":
        val = -val
    return val


def build_groups(src, spec, aliases):
    groups, issues, excluded = defaultdict(list), list(src["issues"]), 0
    kind = src["spec"]["kind"]
    for row in src["rows"]:
        v = row["values"]
        date = v[src["spec"]["date_field"]]
        if not spec["start"] <= date <= spec["end"] or (spec["currency"] and v["currency"] != spec["currency"]):
            excluded += 1
            continue
        if spec["statuses"] and norm(v.get("status")) not in spec["statuses"]:
            if not norm(v.get("status")):
                issues.append({**row, "error": "Filtre için işlem durumu eksik."})
            else:
                excluded += 1
            continue
        try:
            if "company" in src["mapping"] and norm(v.get("company")) != norm(spec["company"]):
                if not norm(v.get("company")):
                    raise ValueError("Şirket sütunu boş.")
                excluded += 1
                continue
            if kind == "movement" and spec["opening"] != "none" and opening(v.get("opening")) and spec["opening"] == "exclude":
                excluded += 1
                continue
            token = identity(v, spec["group"])
            if not token:
                raise ValueError("Seçili gruplama için cari kimliği eksik.")
            token = aliases.get(token, token)
            groups[(group_period(date, spec), v["currency"], token)].append(row)
        except ValueError as exc:
            issues.append({**row, "error": str(exc)})
    return groups, issues, excluded


def aggregate(rows, src, spec, period, *, role="a"):
    if not rows:
        return None, "", []
    kind = src["spec"]["kind"]
    if kind == "movement":
        return sum(value_for(r["values"], src, spec, role=role) for r in rows), "", rows
    accounts = defaultdict(list)
    for r in rows:
        accounts[norm(r["values"].get("account"))].append(r)
    if len(accounts) > 1 and "" in accounts:
        return None, "Bazı bakiye satırlarının cari kodu eksik.", []
    date_field = src["spec"]["date_field"]
    selected = []
    for entries in accounts.values():
        if kind == "snapshot":
            hits = [r for r in entries if r["values"][date_field] == period]
            if len(hits) != 1:
                return None, "Her cari için dönem bitişinde tek bakiye kaydı gerekiyor.", []
            selected.extend(hits)
        else:
            latest = max(r["values"][date_field] for r in entries)
            hits = [r for r in entries if r["values"][date_field] == latest]
            if len(hits) > 1:
                positions = [r["values"].get("sequence") for r in hits]
                if None in positions or len(set(positions)) != len(positions):
                    return None, "Aynı gün içindeki bakiye hareketlerinin sırası belirlenemedi.", []
                hits = [max(hits, key=lambda r: r["values"]["sequence"])]
            selected.extend(hits)
    return sum(value_for(r["values"], src, spec, role=role) for r in selected), "", selected


def _row_doc(v, shared):
    field = "document" if v.get("document") and "document" in shared else "voucher"
    return (norm(v.get(field)) if field in shared else ""), field


def record_matches(rows_a, rows_b, a, b, spec):
    """Staged deterministic matching: doc key -> amount/date -> sign flip -> bounded 1:N (<=3) -> leftovers."""
    shared = a["mapping"].keys() & b["mapping"].keys()
    df_a, df_b = a["spec"]["date_field"], b["spec"]["date_field"]
    tol = spec["tolerance"]
    used_a: set[int] = set()
    used_b: set[int] = set()
    output = []

    val_a = {r["number"]: value_for(r["values"], a, spec, role="a") for r in rows_a}
    val_b = {r["number"]: value_for(r["values"], b, spec, role="b") for r in rows_b}

    # Stage 1: Strong document key (+ currency)
    idx_a: dict[tuple[str, str], list] = defaultdict(list)
    idx_b: dict[tuple[str, str], list] = defaultdict(list)
    for r in rows_a:
        doc, _ = _row_doc(r["values"], shared)
        if doc:
            idx_a[(doc, r["values"]["currency"])].append(r)
    for r in rows_b:
        doc, _ = _row_doc(r["values"], shared)
        if doc:
            idx_b[(doc, r["values"]["currency"])].append(r)

    for pair in sorted(set(idx_a) & set(idx_b)):
        la, lb = idx_a[pair], idx_b[pair]
        doc = pair[0]
        if len(la) == 1 and len(lb) == 1:
            ra, rb = la[0], lb[0]
            va, vb = val_a[ra["number"]], val_b[rb["number"]]
            used_a.add(ra["number"])
            used_b.add(rb["number"])
            if va == vb:
                res, ev = MATCH, "Veride doğrulandı"
            elif abs(va - vb) <= tol:
                res, ev = TOLERANCE, "Veride doğrulandı"
            elif va != 0 and va == -vb:
                res, ev = SIGN_DIFF, "Veride doğrulandı"
            else:
                res, ev = DIFF, "Veride doğrulandı"
            output.append({
                "document": doc, "result": res, "stage": "belge_anahtari",
                "rule": "Güçlü belge numarası bire-bir eşleşmesi", "evidence_status": ev,
                "a": [ra["number"]], "b": [rb["number"]],
                "a_row_ids": [ra.get("row_id", "")], "b_row_ids": [rb.get("row_id", "")],
            })
        else:
            for r in la:
                used_a.add(r["number"])
            for r in lb:
                used_b.add(r["number"])
            output.append({
                "document": doc, "result": AMBIG, "stage": "belge_anahtari",
                "rule": "Aynı belge numarasında birden fazla satır (otomatik seçim yapılmadı)",
                "evidence_status": "Yetersiz veri",
                "a": [r["number"] for r in la], "b": [r["number"] for r in lb],
                "a_row_ids": [r.get("row_id", "") for r in la], "b_row_ids": [r.get("row_id", "") for r in lb],
            })

    # Stage 2: Exact amount + date on remaining unconsumed rows
    rem_a = [r for r in rows_a if r["number"] not in used_a]
    rem_b = [r for r in rows_b if r["number"] not in used_b]
    ad_a: dict[tuple[int, str, str], list] = defaultdict(list)
    ad_b: dict[tuple[int, str, str], list] = defaultdict(list)
    for r in rem_a:
        ad_a[(val_a[r["number"]], r["values"][df_a], r["values"]["currency"])].append(r)
    for r in rem_b:
        ad_b[(val_b[r["number"]], r["values"][df_b], r["values"]["currency"])].append(r)

    for k in sorted(set(ad_a) & set(ad_b)):
        la, lb = ad_a[k], ad_b[k]
        if len(la) == 1 and len(lb) == 1:
            ra, rb = la[0], lb[0]
            used_a.add(ra["number"])
            used_b.add(rb["number"])
            doc_a, _ = _row_doc(ra["values"], shared)
            doc_b, _ = _row_doc(rb["values"], shared)
            output.append({
                "document": doc_a or doc_b or f"Tutar/tarih ({k[1]})",
                "result": MATCH, "stage": "tutar_tarih",
                "rule": "Aynı tutar ve tarih adayı (tekil)", "evidence_status": "Olası",
                "a": [ra["number"]], "b": [rb["number"]],
                "a_row_ids": [ra.get("row_id", "")], "b_row_ids": [rb.get("row_id", "")],
            })
        else:
            for r in la:
                used_a.add(r["number"])
            for r in lb:
                used_b.add(r["number"])
            output.append({
                "document": f"Eşit güçlü tutar/tarih adayları ({k[1]})",
                "result": AMBIG, "stage": "tutar_tarih",
                "rule": "Eşit güçlü birden fazla aday (keyfî seçim yapılmadı)", "evidence_status": "Yetersiz veri",
                "a": [r["number"] for r in la], "b": [r["number"] for r in lb],
                "a_row_ids": [r.get("row_id", "") for r in la], "b_row_ids": [r.get("row_id", "") for r in lb],
            })

    # Stage 3: Sign-flip detection on unconsumed rows (same date & opposite amount)
    rem_a = [r for r in rows_a if r["number"] not in used_a]
    rem_b = [r for r in rows_b if r["number"] not in used_b]
    for ra in list(rem_a):
        va = val_a[ra["number"]]
        if va == 0:
            continue
        cands = [
            rb for rb in rem_b
            if rb["number"] not in used_b
            and val_b[rb["number"]] == -va
            and rb["values"]["currency"] == ra["values"]["currency"]
            and rb["values"][df_b] == ra["values"][df_a]
        ]
        if len(cands) == 1:
            rb = cands[0]
            used_a.add(ra["number"])
            used_b.add(rb["number"])
            doc_a, _ = _row_doc(ra["values"], shared)
            output.append({
                "document": doc_a or f"İşaret farkı ({ra['values'][df_a]})",
                "result": SIGN_DIFF, "stage": "isaret_farki",
                "rule": "Aynı tarihte ters işaretli tutar eşleşmesi", "evidence_status": "Olası",
                "a": [ra["number"]], "b": [rb["number"]],
                "a_row_ids": [ra.get("row_id", "")], "b_row_ids": [rb.get("row_id", "")],
            })

    # Stage 4: Bounded many-to-one / one-to-many (<=3 rows, pool <= MAX_MULTI_POOL)
    rem_a = [r for r in rows_a if r["number"] not in used_a]
    rem_b = [r for r in rows_b if r["number"] not in used_b]
    if rem_a and rem_b:
        if len(rem_a) > MAX_MULTI_POOL or len(rem_b) > MAX_MULTI_POOL:
            output.append({
                "document": f"Çoklu eşleşme araması sınırlı (A:{len(rem_a)}, B:{len(rem_b)} > {MAX_MULTI_POOL})",
                "result": SEARCH_LIMITED, "stage": "coklu_aday",
                "rule": f"Aday kümesi {MAX_MULTI_POOL} satırı aştığı için çoklu arama sınırlandı",
                "evidence_status": "Yetersiz veri",
                "a": [r["number"] for r in rem_a], "b": [r["number"] for r in rem_b],
                "a_row_ids": [r.get("row_id", "") for r in rem_a], "b_row_ids": [r.get("row_id", "") for r in rem_b],
            })
        else:
            # 1 A -> 2..3 B
            for ra in list(rem_a):
                if ra["number"] in used_a:
                    continue
                target = val_a[ra["number"]]
                pool_b = [rb for rb in rem_b if rb["number"] not in used_b and rb["values"]["currency"] == ra["values"]["currency"]]
                hits = []
                for k_size in range(2, min(MAX_MULTI_SIZE, len(pool_b)) + 1):
                    for combo in combinations(pool_b, k_size):
                        if sum(val_b[x["number"]] for x in combo) == target:
                            hits.append(combo)
                            if len(hits) > 1:
                                break
                    if len(hits) > 1:
                        break
                if len(hits) == 1:
                    combo = hits[0]
                    used_a.add(ra["number"])
                    for x in combo:
                        used_b.add(x["number"])
                    output.append({
                        "document": f"1-N aday ({len(combo)} satır B)",
                        "result": MULTI_MATCH, "stage": "coklu_aday",
                        "rule": f"1 A satırı = {len(combo)} B satırı toplamı (en fazla {MAX_MULTI_SIZE} satır)",
                        "evidence_status": "Olası",
                        "a": [ra["number"]], "b": [x["number"] for x in combo],
                        "a_row_ids": [ra.get("row_id", "")], "b_row_ids": [x.get("row_id", "") for x in combo],
                    })
            # 2..3 A -> 1 B
            for rb in list(rem_b):
                if rb["number"] in used_b:
                    continue
                target = val_b[rb["number"]]
                pool_a = [ra for ra in rem_a if ra["number"] not in used_a and ra["values"]["currency"] == rb["values"]["currency"]]
                hits = []
                for k_size in range(2, min(MAX_MULTI_SIZE, len(pool_a)) + 1):
                    for combo in combinations(pool_a, k_size):
                        if sum(val_a[x["number"]] for x in combo) == target:
                            hits.append(combo)
                            if len(hits) > 1:
                                break
                    if len(hits) > 1:
                        break
                if len(hits) == 1:
                    combo = hits[0]
                    used_b.add(rb["number"])
                    for x in combo:
                        used_a.add(x["number"])
                    output.append({
                        "document": f"N-1 aday ({len(combo)} satır A)",
                        "result": MULTI_MATCH, "stage": "coklu_aday",
                        "rule": f"{len(combo)} A satırı toplamı = 1 B satırı (en fazla {MAX_MULTI_SIZE} satır)",
                        "evidence_status": "Olası",
                        "a": [x["number"] for x in combo], "b": [rb["number"]],
                        "a_row_ids": [x.get("row_id", "") for x in combo], "b_row_ids": [rb.get("row_id", "")],
                    })

    # Stage 5: Unconsumed rows -> ONLY_A / ONLY_B (plus same-side duplicate hint)
    left_rem = [r for r in rows_a if r["number"] not in used_a]
    right_rem = [r for r in rows_b if r["number"] not in used_b]
    seen_a: dict[tuple[str, int], int] = defaultdict(int)
    for r in left_rem:
        doc, _ = _row_doc(r["values"], shared)
        seen_a[(doc, val_a[r["number"]])] += 1
    seen_b: dict[tuple[str, int], int] = defaultdict(int)
    for r in right_rem:
        doc, _ = _row_doc(r["values"], shared)
        seen_b[(doc, val_b[r["number"]])] += 1

    for r in left_rem:
        doc, _ = _row_doc(r["values"], shared)
        is_dup = bool(doc) and seen_a[(doc, val_a[r["number"]])] > 1
        output.append({
            "document": doc or f"Satır #{r['number']}",
            "result": DUPLICATE if is_dup else ONLY_A,
            "stage": "eslesmeyen",
            "rule": "Aynı tarafta mükerrer belge+tutar adayı" if is_dup else "Karşı kaynakta eşleşen satır yok",
            "evidence_status": "Olası" if is_dup else "Veride doğrulandı",
            "a": [r["number"]], "b": [],
            "a_row_ids": [r.get("row_id", "")], "b_row_ids": [],
        })
    for r in right_rem:
        doc, _ = _row_doc(r["values"], shared)
        is_dup = bool(doc) and seen_b[(doc, val_b[r["number"]])] > 1
        output.append({
            "document": doc or f"Satır #{r['number']}",
            "result": DUPLICATE if is_dup else ONLY_B,
            "stage": "eslesmeyen",
            "rule": "Aynı tarafta mükerrer belge+tutar adayı" if is_dup else "Bizim defterde eşleşen satır yok",
            "evidence_status": "Olası" if is_dup else "Veride doğrulandı",
            "a": [], "b": [r["number"]],
            "a_row_ids": [], "b_row_ids": [r.get("row_id", "")],
        })
    return output


def _build_currency_summary(results):
    summary = {}
    for r in results:
        cur = r["currency"]
        entry = summary.setdefault(cur, {
            "currency": cur,
            "a_total": 0,
            "b_total": 0,
            "net_diff": 0,
            "open_abs_total": 0,
            "matched_count": 0,
            "tolerance_count": 0,
            "open_count": 0,
            "uncomparable_count": 0,
        })
        if r["result"] in (SCOPE, QUALITY):
            entry["uncomparable_count"] += 1
            continue
        if r.get("a") is not None:
            entry["a_total"] += r["a"]
        if r.get("b") is not None:
            entry["b_total"] += r["b"]
        if r["result"] == MATCH:
            entry["matched_count"] += 1
        elif r["result"] == TOLERANCE:
            entry["tolerance_count"] += 1
            entry["open_abs_total"] += abs(r.get("delta") or 0)
        elif r["result"] != SINGLE:
            entry["open_count"] += 1
            entry["open_abs_total"] += abs(r.get("delta") or 0)
    for entry in summary.values():
        entry["net_diff"] = entry["a_total"] - entry["b_total"]
    return dict(sorted(summary.items()))


def compare(state, payload):
    a = state["sources"].get(payload.get("a"))
    b_id = payload.get("b")
    b = state["sources"].get(b_id)
    if not a or (b_id and not b) or (b and a["digest"] == b["digest"] and a["sheet"] == b["sheet"]):
        raise ValueError("A kaynağı ve karşılaştırma için farklı bir B kaynağı seçin.")
    spec = settings(payload)
    sources = [a] + ([b] if b else [])
    for src in sources:
        if spec["statuses"] and "status" not in src["mapping"]:
            raise ValueError("Durum filtrelemek için işlem durumu sütununu eşleştirin.")
        if spec["opening"] != "none" and src["spec"]["kind"] == "movement" and "opening" not in src["mapping"]:
            raise ValueError("Devir kayıtları için devir sütununu eşleştirin.")
    aliases = {
        entry["b"]: entry["a"]
        for entry in state["aliases"]
        if entry["company"] == norm(spec["company"]) and entry["group"] == spec["group"] and entry["active"]
    }
    alias_versions = sorted(
        int(entry.get("version", 1))
        for entry in state["aliases"]
        if entry["company"] == norm(spec["company"]) and entry["group"] == spec["group"] and entry["active"]
    )
    lineage = key([
        norm(spec["company"]), spec["group"], spec["bucket"], spec["sign"], spec["b_perspective"],
        spec["opening"], spec["statuses"], spec["tax_scope"], [src["spec"] for src in sources], spec["currency"],
    ])
    approval_digest = key([
        a["digest"], b["digest"] if b else "", a["mapping"], b["mapping"] if b else {}, spec, aliases, alias_versions,
    ])
    run_id = key([a["id"], b_id or "", spec, aliases, alias_versions])
    if run_id in state["runs"]:
        return state["runs"][run_id]

    left, issue_a, excluded_a = build_groups(a, spec, {})
    right, issue_b, excluded_b = build_groups(b, spec, aliases) if b else ({}, [], 0)
    measure = a["spec"]["measure"]
    blocks = []
    if b:
        if not spec["confirm"]:
            blocks.append("Dosya kapsamlarının aynı olduğu onaylanmadı.")
        if measure != b["spec"]["measure"]:
            blocks.append("Hareket toplamı, işlem tutarı ve bakiye farklı ölçülerdir.")
        if a["spec"]["date_field"] != b["spec"]["date_field"]:
            blocks.append("Kaynaklarda farklı tarih alanları seçildi.")
        if any(
            role not in spec["coverage"] or spec["coverage"][role][0] > spec["start"] or spec["coverage"][role][1] < spec["end"]
            for role in ("a", "b")
        ):
            blocks.append("İki kaynak da seçilen tarih aralığını kapsamalı.")

    quality = bool(issue_a or issue_b)
    valid_keys = sorted(set(left) | set(right))
    left_period_tokens = {(p, t) for p, _, t in left}
    right_period_tokens = {(p, t) for p, _, t in right}
    lookup_a, lookup_b = defaultdict(list), defaultdict(list)
    for period, currency, token in left:
        if (period, currency, token) not in right:
            lookup_a[(period, currency)].append(token)
    for period, currency, token in right:
        if (period, currency, token) not in left:
            lookup_b[(period, currency)].append(token)

    results, links = [], {}
    for group_key in valid_keys:
        period, currency, token = group_key
        ra, rb = left.get(group_key, []), right.get(group_key, [])
        title = (ra or rb)[0]["values"].get("title") or token
        va, ea, sa = aggregate(ra, a, spec, period, role="a")
        vb, eb, sb = aggregate(rb, b, spec, period, role="b") if b else (None, "", [])
        delta, suggestion = None, []
        reasons = list(blocks)
        within_tolerance = False
        if blocks:
            result = SCOPE
        elif quality or ea or eb:
            result = QUALITY
        elif not b:
            result = SINGLE
        elif (not ra and (period, token) in left_period_tokens) or (not rb and (period, token) in right_period_tokens):
            result = SCOPE
            reasons.append("Karşı kaynakta aynı cari ve dönem farklı para biriminde.")
        elif not ra or not rb:
            if spec["group"] == "title":
                pool = lookup_b[(period, currency)] if ra else lookup_a[(period, currency)]
                suggestion = get_close_matches(token, pool, n=3, cutoff=.72)
            result = AMBIG if suggestion else ONLY_A if ra else ONLY_B
            if result != AMBIG:
                delta = (va if va is not None else 0) - (vb if vb is not None else 0)
        else:
            delta = va - vb
            if delta == 0:
                result = MATCH
            elif abs(delta) <= spec["tolerance"]:
                result = TOLERANCE
                within_tolerance = True
                reasons.append("Fark tolerans sınırları içinde; satır silinmedi ve otomatik kapatılmadı.")
            elif va != 0 and va == -vb:
                result = SIGN_DIFF
                reasons.append("İki kaynakta aynı mutlak tutar ters işaretle görünüyor; bakış açısını veya borç/alacak yönünü kontrol edin.")
            else:
                result = DIFF

        reasons += [x for x in (ea, eb) if x]
        if quality:
            reasons.append("Bir kaynakta kapsamı etkileyebilecek sorunlu satır var. Tutarlar önizleme niteliğinde.")
        if b and measure == "balance":
            reasons.append("Bakiye satırları farkın hangi faturadan geldiğini kanıtlamaz. Hareket ayrıntısı gerekir.")
        identifier = key([run_id, period, currency, token])
        results.append({
            "id": identifier, "token": token, "title": title, "period": period, "currency": currency,
            "a": va, "b": vb, "delta": delta, "result": result, "within_tolerance": within_tolerance,
            "suggestion": suggestion, "reason": " ".join(reasons),
            "rows_a": [r["number"] for r in ra], "rows_b": [r["number"] for r in rb],
            "used_a": [r["number"] for r in sa], "used_b": [r["number"] for r in sb],
        })
        if ra and rb and b and not blocks and not quality and a["spec"]["kind"] == b["spec"]["kind"] == "movement":
            links[identifier] = record_matches(ra, rb, a, b, spec)

    prior = next((run["id"] for run in reversed(list(state["runs"].values())) if run["lineage"] == lineage), None)
    currency_summary = _build_currency_summary(results)
    run = {
        "id": run_id, "at": now(), "lineage": lineage, "prior": prior, "a": a["id"], "b": b_id or "",
        "spec": spec, "measure": measure, "blocks": blocks, "results": results, "links": links,
        "issues_a": issue_a, "issues_b": issue_b, "excluded_a": excluded_a, "excluded_b": excluded_b,
        "aliases": aliases, "alias_versions": alias_versions, "approval_digest": approval_digest,
        "currency_summary": currency_summary,
    }
    state["runs"][run_id] = run
    return run
