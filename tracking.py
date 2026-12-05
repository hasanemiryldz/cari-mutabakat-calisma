import base64
import binascii
from copy import deepcopy
from difflib import SequenceMatcher
import re

from control import MATCH, SINGLE, STATUSES, compare, identity
from core.parsing import day
from core.workspace_core import log_audit_event
from sources import GROUPS, norm
from storage import key, now

REPORT_FIELDS = {
    "title": "Unvan",
    "token": "Cari anahtarı",
    "period": "Dönem bitişi",
    "currency": "Para birimi",
    "a": "A kaynağı",
    "b": "B kaynağı",
    "delta": "Fark (A − B)",
    "result": "Kontrol sonucu",
    "status": "Takip durumu",
    "note": "Açıklama",
    "owner": "Sorumlu",
    "verification": "Düzeltme doğrulaması",
    "source_a": "A kaynak satırları",
    "source_b": "B kaynak satırları",
    "reason": "Kapsam veya belirsizlik",
}
DEFAULT = list(REPORT_FIELDS)
CLOSING_CATEGORIES = [
    "düzeltildi",
    "dönem farkı açıklandı",
    "mükerrer olmadığı doğrulandı",
    "eşleştirme düzeltildi",
    "gerekçeli kabul",
    "diğer",
]


def run_of(state, identifier):
    run = state["runs"].get(identifier)
    if not run:
        raise ValueError("Kontrol çalıştırması bulunamadı.")
    return run


def summary(run):
    return {k: v for k, v in run.items() if k not in ("results", "links", "issues_a", "issues_b")} | {
        "count": len(run["results"]),
        "quality_a": len(run["issues_a"]),
        "quality_b": len(run["issues_b"]),
    }


def _collect_tax_ids_for_keys(state, company, group):
    """Map normalized group key -> set of non-empty VKN/TCKN values observed in sources."""
    comp_norm = norm(company)
    tax_map: dict[str, set[str]] = {}
    for src in (state.get("sources") or {}).values():
        for row in src.get("rows", []):
            v = row["values"]
            if "company" in src["mapping"] and comp_norm and norm(v.get("company")) != comp_norm:
                continue
            tok = identity(v, group)
            tid = re.sub(r"\s+", "", str(v.get("tax_id") or ""))
            if tok and tid:
                tax_map.setdefault(tok, set()).add(tid)
    return tax_map


def source_keys(state, company, group):
    """Return distinct party keys observed across uploaded sources for company & group."""
    if group not in GROUPS:
        return {"keys": []}
    comp_norm = norm(company)
    seen: dict[str, dict] = {}
    for src in (state.get("sources") or {}).values():
        for row in src.get("rows", []):
            v = row["values"]
            if "company" in src["mapping"] and comp_norm and norm(v.get("company")) != comp_norm:
                continue
            tok = identity(v, group)
            if tok and tok not in seen:
                seen[tok] = {
                    "key": tok,
                    "title": v.get("title") or tok,
                    "tax_id": str(v.get("tax_id") or ""),
                    "source": src["name"],
                }
    return {"keys": sorted(seen.values(), key=lambda x: x["key"])}


def suggest_aliases(state, company, group, source_a_id="", source_b_id=""):
    """Suggest candidate counterparty aliases with explicit evidence; block conflicting VKN/TCKN."""
    if group not in GROUPS:
        return {"suggestions": []}
    src_a = state["sources"].get(source_a_id)
    src_b = state["sources"].get(source_b_id)
    if not src_a or not src_b:
        return {"suggestions": []}
    comp_norm = norm(company)
    keys_a, keys_b = {}, {}
    for src, bucket in ((src_a, keys_a), (src_b, keys_b)):
        for row in src.get("rows", []):
            v = row["values"]
            if "company" in src["mapping"] and comp_norm and norm(v.get("company")) != comp_norm:
                continue
            tok = identity(v, group)
            if tok:
                entry = bucket.setdefault(tok, {"title": v.get("title") or tok, "tax_ids": set()})
                tid = re.sub(r"\s+", "", str(v.get("tax_id") or ""))
                if tid:
                    entry["tax_ids"].add(tid)

    existing_b = {
        e["b"] for e in state.get("aliases", [])
        if e["active"] and e["company"] == comp_norm and e["group"] == group
    }
    suggestions = []
    for ka, ia in sorted(keys_a.items()):
        if ka in keys_b:
            continue
        for kb, ib in sorted(keys_b.items()):
            if kb in keys_a or kb in existing_b:
                continue
            # Hard block on conflicting non-empty VKN/TCKN
            if ia["tax_ids"] and ib["tax_ids"] and not (ia["tax_ids"] & ib["tax_ids"]):
                continue
            shared_tax = sorted(ia["tax_ids"] & ib["tax_ids"])
            if shared_tax:
                suggestions.append({
                    "a": ka,
                    "b": kb,
                    "a_title": ia["title"],
                    "b_title": ib["title"],
                    "basis": "Aynı geçerli VKN/TCKN + unvan varyasyonu",
                    "evidence": f"Ortak VKN/TCKN: {shared_tax[0]}",
                    "requires_approval": True,
                })
                continue
            sim = SequenceMatcher(None, norm(ia["title"]), norm(ib["title"])).ratio()
            if sim >= 0.72:
                suggestions.append({
                    "a": ka,
                    "b": kb,
                    "a_title": ia["title"],
                    "b_title": ib["title"],
                    "basis": "Benzer unvan (tek başına kimlik kanıtı değildir; kullanıcı onayı gerekir)",
                    "evidence": f"Unvan benzerliği: {ia['title']} ↔ {ib['title']}",
                    "requires_approval": True,
                })
    return {"suggestions": suggestions[:25]}


def preview_alias_impact(state, company, group, a_key, b_key):
    """Recalculate past compatible runs in-memory (read-only) to report real impact count."""
    comp_norm = norm(company)
    a_norm, b_norm = norm(a_key), norm(b_key)
    if not comp_norm or group not in GROUPS or not a_norm or not b_norm or a_norm == b_norm:
        raise ValueError("Geçerli şirket, gruplama ve farklı A/B anahtarları girin.")
    compatible = [
        r for r in state.get("runs", {}).values()
        if norm(r["spec"]["company"]) == comp_norm and r["spec"]["group"] == group and r.get("b")
    ]
    changed_results = 0
    for run in compatible:
        sim_state = {
            "sources": state["sources"],
            "runs": {},
            "aliases": [
                *deepcopy(state.get("aliases", [])),
                {"id": "preview", "company": comp_norm, "group": group, "a": a_norm, "b": b_norm, "active": True, "version": 999999},
            ],
        }
        payload = {
            "a": run["a"],
            "b": run["b"],
            **run["spec"],
            "statuses": ",".join(run["spec"].get("statuses") or []),
            "tolerance": str((run["spec"].get("tolerance") or 0) / 100),
            "a_start": (run["spec"].get("coverage", {}).get("a") or ["", ""])[0],
            "a_end": (run["spec"].get("coverage", {}).get("a") or ["", ""])[1],
            "b_start": (run["spec"].get("coverage", {}).get("b") or ["", ""])[0],
            "b_end": (run["spec"].get("coverage", {}).get("b") or ["", ""])[1],
        }
        new_run = compare(sim_state, payload)
        old_sig = {(x["period"], x["currency"], x["token"]): (x["result"], x["delta"]) for x in run["results"]}
        new_sig = {(x["period"], x["currency"], x["token"]): (x["result"], x["delta"]) for x in new_run["results"]}
        for k in set(old_sig) | set(new_sig):
            if old_sig.get(k) != new_sig.get(k):
                changed_results += 1
    return {
        "runs_recalculated": len(compatible),
        "changed_results": changed_results,
        "summary": f"Geçmiş {len(compatible)} çalıştırma yeniden hesaplandı; {changed_results} satır sonucu değişirdi (geçmiş değiştirilmedi).",
    }


def verify_detailed(state, old, row, candidate):
    """Verify full or partial fix against a newer run, checking scope compatibility."""
    if not candidate:
        return {
            "status": "doğrulanamadı",
            "label": "Sonraki kontrol bağlanmadı",
            "previous_delta": row.get("delta"),
            "verified_change": 0,
            "remaining_delta": row.get("delta"),
            "candidate_run_id": "",
        }
    new = run_of(state, candidate)
    if old["id"] == new["id"] or list(state["runs"]).index(old["id"]) >= list(state["runs"]).index(new["id"]):
        raise ValueError("Doğrulama için bu kontrolden sonra üretilen bir çalıştırma seçin.")
    fields = ("start", "end", "bucket", "group", "sign", "b_perspective", "currency", "statuses", "tax_scope", "opening", "coverage")
    if (
        old["lineage"] != new["lineage"]
        or old["aliases"] != new["aliases"]
        or old.get("rule_versions") != new.get("rule_versions")
        or any(old["spec"].get(k) != new["spec"].get(k) for k in fields)
    ):
        return {
            "status": "kapsam karşılaştırılamıyor",
            "label": "Doğrulanamadı · dönem, eşleştirme veya kapsam değişti",
            "previous_delta": row.get("delta"),
            "verified_change": 0,
            "remaining_delta": row.get("delta"),
            "candidate_run_id": new["id"],
        }
    old_digests = [state["sources"][old[x]]["digest"] for x in ("a", "b") if old[x]]
    new_digests = [state["sources"][new[x]]["digest"] for x in ("a", "b") if new[x]]
    if sorted(old_digests) == sorted(new_digests):
        return {
            "status": "doğrulanamadı",
            "label": "Doğrulanamadı · güncellenmiş kaynak yok",
            "previous_delta": row.get("delta"),
            "verified_change": 0,
            "remaining_delta": row.get("delta"),
            "candidate_run_id": new["id"],
        }
    current = next((r for r in new["results"] if all(r[k] == row[k] for k in ("token", "period", "currency"))), None)
    prev_delta = row.get("delta") or 0
    if current and current["result"] == MATCH and current["delta"] == 0:
        return {
            "status": "veride doğrulandı",
            "label": "Sonraki veride farkın kapandığı doğrulandı",
            "previous_delta": prev_delta,
            "verified_change": prev_delta,
            "remaining_delta": 0,
            "candidate_run_id": new["id"],
        }
    if current and current.get("delta") is not None and abs(current["delta"]) < abs(prev_delta):
        rem = current["delta"]
        verified_change = prev_delta - rem
        return {
            "status": "kısmen doğrulandı",
            "label": f"Kısmen doğrulandı · kalan fark: {rem / 100:.2f} {row['currency']}",
            "previous_delta": prev_delta,
            "verified_change": verified_change,
            "remaining_delta": rem,
            "candidate_run_id": new["id"],
        }
    return {
        "status": "doğrulanamadı",
        "label": "Doğrulanamadı · iki kaynakta sıfır fark gösterilmedi",
        "previous_delta": prev_delta,
        "verified_change": 0,
        "remaining_delta": current.get("delta") if current else prev_delta,
        "candidate_run_id": new["id"],
    }


def verify(state, old, row, candidate):
    """Backwards-compatible string label wrapper for verify_detailed."""
    return verify_detailed(state, old, row, candidate)["label"]


def follow(state, body):
    run = run_of(state, body["run"])
    row = next((r for r in run["results"] if r["id"] == body["id"]), None)
    if not row or row["result"] in (MATCH, SINGLE):
        raise ValueError("Takip için bir bulgu seçin.")
    status = body.get("status")
    note = str(body.get("note", "")).strip()
    reason = str(body.get("reason", "")).strip()
    category = str(body.get("category", "")).strip()
    due_date = day(body["due_date"]) if str(body.get("due_date") or "").strip() else ""
    if status not in STATUSES or (status == STATUSES[-1] and not reason):
        raise ValueError("Geçerli durum seçin. Kapatırken kapatma nedenini girin.")
    if category and category not in CLOSING_CATEGORIES:
        raise ValueError("Geçerli bir kapatma kategorisi seçin.")
    corrected = bool(body.get("corrected"))
    candidate = body.get("candidate", "")
    if candidate and not corrected:
        raise ValueError("Sonraki kontrolü bağlamak için düzeltme beyanını işaretleyin.")
    vdetail = verify_detailed(state, run, row, candidate) if corrected else {
        "status": "doğrulanamadı",
        "label": "Düzeltme beyanı yok",
        "previous_delta": row.get("delta"),
        "verified_change": 0,
        "remaining_delta": row.get("delta"),
        "candidate_run_id": "",
    }
    track = state["follow"].setdefault(row["id"], {"history": [], "evidence": []})
    if body.get("evidence"):
        item = body["evidence"]
        try:
            raw = base64.b64decode(item["data"], validate=True)
        except (TypeError, binascii.Error) as exc:
            raise ValueError("Kanıt dosyası okunamadı.") from exc
        if not raw or len(raw) > 5 * 1024 * 1024:
            raise ValueError("Kanıt dosyası en fazla 5 MB olmalı.")
        name = str(item["name"]).replace("\\", "/").split("/")[-1][:200]
        eid = key([row["id"], item["data"]])
        if eid not in track["evidence"]:
            state["evidence"][eid] = {"data": item["data"], "name": name}
            track["evidence"].append(eid)
    fields = {
        "status": status,
        "note": note,
        "reason": reason,
        "category": category or ("gerekçeli kabul" if status == STATUSES[-1] and not corrected else ""),
        "due_date": due_date,
        "owner": str(body.get("owner", "")).strip(),
        "corrected": corrected,
        "candidate": candidate,
        "verification": vdetail["label"],
        "verification_detail": vdetail,
    }
    track.update(fields)
    track["history"].append({"at": now(), **fields})
    log_audit_event(
        state,
        body.get("actor") or fields["owner"] or "kullanici",
        "finding",
        row["id"],
        f"takip:{status}",
        detail=reason or note,
    )
    return fields


def detail(state, body):
    run = run_of(state, body["run"])
    row = next((r for r in run["results"] if r["id"] == body["id"]), None)
    if not row:
        raise ValueError("Sonuç bulunamadı.")
    sources = {}
    for role in ("a", "b"):
        if run[role]:
            source = state["sources"][run[role]]
            indices = set(row["rows_" + role])
            sources[role] = {
                "name": source["name"],
                "sheet": source["sheet"],
                "header": source["header"],
                "rows": [r for r in source["rows"] if r["number"] in indices],
            }
    tracking = state["follow"].get(row["id"], {})
    reopen_recommended = False
    reopen_warning = ""
    if tracking.get("status") == STATUSES[-1]:
        run_ids = list(state["runs"].keys())
        pos = run_ids.index(run["id"])
        for newer_id in run_ids[pos + 1:]:
            newer = state["runs"][newer_id]
            if newer["lineage"] != run["lineage"]:
                continue
            hit = next((r for r in newer["results"] if all(r[k] == row[k] for k in ("token", "period", "currency"))), None)
            if hit and hit["result"] != MATCH and (hit.get("delta") or 0) != 0:
                reopen_recommended = True
                reopen_warning = f"Daha yeni çalıştırmada ({newer_id[:8]}) bu cari için fark yeniden görünüyor; bulguyu yeniden açmanız önerilir (geçmiş karar değiştirilmedi)."
                break
    return {
        "row": row,
        "sources": sources,
        "tracking": tracking,
        "links": run["links"].get(row["id"], []),
        "reopen_recommended": reopen_recommended,
        "reopen_warning": reopen_warning,
        "evidence": [{"id": eid, "name": state["evidence"][eid]["name"]} for eid in tracking.get("evidence", [])],
    }


def save_alias(state, body):
    company, group = norm(body.get("company")), body.get("group")
    a, b = norm(body.get("a")), norm(body.get("b"))
    if not company or group not in GROUPS or not a or not b or a == b or not body.get("approved"):
        raise ValueError("A ve B kaynaklarındaki farklı anahtarları girip bu eşleşmeyi onaylayın.")

    active_entries = [
        e for e in state["aliases"]
        if e["active"] and e["company"] == company and e["group"] == group
    ]
    if any(e["b"] == b for e in active_entries):
        raise ValueError("Bu B anahtarı için etkin bir eşleştirme var. Önce önceki eşleştirmeyi kaldırın.")
    # Prevent reverse/transitive cycles
    mapping = {e["b"]: e["a"] for e in active_entries}
    mapping[b] = a
    cur = a
    seen = {b}
    while cur in mapping:
        if cur in seen:
            raise ValueError("Döngüsel cari eşleştirmesi oluşturulamaz.")
        seen.add(cur)
        cur = mapping[cur]

    # Block conflicting non-empty VKN/TCKN
    tax_map = _collect_tax_ids_for_keys(state, company, group)
    tax_a = tax_map.get(a, set())
    tax_b = tax_map.get(b, set())
    if tax_a and tax_b and not (tax_a & tax_b):
        raise ValueError(
            f"Çelişen vergi kimlik numaraları (VKN/TCKN) birleştirilemez: A={sorted(tax_a)[0]} ≠ B={sorted(tax_b)[0]}."
        )

    version = len(state["aliases"]) + 1
    result = {
        "id": key([company, group, a, b, version]),
        "version": version,
        "company": company,
        "group": group,
        "a": a,
        "b": b,
        "active": True,
        "at": now(),
    }
    state["aliases"].append(result)
    log_audit_event(
        state,
        body.get("actor", "kullanici"),
        "alias",
        result["id"],
        "onaylandı",
        version=str(version),
        detail=f"{company} ({group}): {b} → {a}",
    )
    return result


def save_template(state, body):
    run = run_of(state, body["run"])
    name = str(body.get("name", "")).strip()
    if not name:
        raise ValueError("Şablon adı girin.")
    if any(norm(t["name"]) == norm(name) for t in state["templates"].values()):
        raise ValueError("Bu şablon adı zaten kullanılıyor.")
    columns = body.get("columns") or DEFAULT
    if any(k not in REPORT_FIELDS for k in columns):
        raise ValueError("Geçersiz çıktı sütunu.")
    result = {"id": key(name), "name": name, "at": now(), "spec": run["spec"], "roles": {}, "columns": columns}
    for role in ("a", "b"):
        if run[role]:
            src = state["sources"][run[role]]
            result["roles"][role] = {k: src[k] for k in ("header", "heading", "mapping", "spec", "sheet")}
    state["templates"][result["id"]] = result
    log_audit_event(state, body.get("actor", "kullanici"), "template", result["id"], "kaydedildi", detail=name)
    return result


def apply_template(state, body):
    template = state["templates"].get(body.get("id"))
    if not template:
        raise ValueError("Şablon bulunamadı.")
    for role, t in template["roles"].items():
        if not body.get(role):
            raise ValueError("Şablonun " + role.upper() + " kaynağını seçin.")
        current = state["sources"].get(body[role], {})
        if any(current.get(k) != t[k] for k in ("header", "heading", "mapping", "spec")) and not body.get("reviewed"):
            raise ValueError(
                role.upper() + " dosyasının başlıkları, satırı veya eşlemesi değişti. Kaynakları inceleyin ve değişikliği onaylayın."
            )
    return template
