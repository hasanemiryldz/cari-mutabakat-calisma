from collections import defaultdict
import hashlib
import json

from file_reader import money, normalized
from storage import now
from .importer import TYPES

def key(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def empty():
    return {"files": [], "charges": {}, "closures": {}, "services": {}, "findings": {},
            "service_scope": None}


def ingest(state, data, rows, errors, skipped, digest):
    kind, sheet, filename = (data[x] for x in ("kind", "sheet", "name"))
    if any(f["hash"] == digest and f["sheet"] == sheet and f["kind"] == kind for f in state["files"]):
        raise ValueError("Bu dosya ve sayfa daha önce içe aktarıldı.")
    if not rows:
        raise ValueError("İçe aktarılabilecek satır yok.")
    if errors and not data.get("allow_partial"):
        raise ValueError("Sorunlu satırları düzeltin veya yalnızca geçerli satırları içe aktarmayı onaylayın.")
    mode = "Örnek veri" if data.get("example") else "Gerçek veri"
    if state["files"] and mode != state["files"][0]["mode"]:
        raise ValueError("Örnek ve gerçek veriler için ayrı çalışma alanı kullanın.")
    groups = defaultdict(list)
    for row in rows:
        values = row["values"]
        group = values["Fatura No"] if kind == "charges" else values["Abonelik"]
        groups[group].append(row)
    currencies = sorted({r["values"]["Para Birimi"] for r in rows}) if kind == "charges" else []
    source_total = None
    if str(data.get("source_total", "")).strip():
        if kind != "charges" or not data.get("same_scope") or not data.get("scope", "").strip() or len(currencies) != 1 or errors:
            raise ValueError("Karşılaştırma için aynı kapsamı belirtin. Tek para birimi ve eksiksiz satırlar gerekir.")
        source_total = money(data["source_total"])
    totals = defaultdict(int)
    inserted, ignored = 0, []
    for group, batch in groups.items():
        signature = key(sorted(key(r["values"], r["extra"]) for r in batch))
        group_id = key(group)
        existing = state[kind].get(group_id)
        if existing:
            if existing["signature"] != signature:
                raise ValueError(f"{group} kayıtlı ve içeriği farklı. İçe aktarma iptal edildi. Çakışan kaydı kaynakta inceleyin.")
            ignored.append(group)
        else:
            for row in batch:
                row["source"] = {"file": filename, "sheet": sheet, "row": row["number"], "hash": digest}
            state[kind][group_id] = {"rows": batch, "signature": signature}
            inserted += len(batch)
        if kind == "charges":
            for row in batch:
                values = row["values"]
                totals[values["Para Birimi"]] += values["Tutar"]
    periods = sorted({value for r in rows for name, value in r["values"].items()
                      if kind == "charges" and name in ("Dönem Başlangıcı", "Dönem Bitişi")})
    scope = str(data.get("scope", "")).strip()
    difference = next(iter(totals.values())) - source_total if source_total is not None else None
    status = ("Uyumsuz" if difference else "Eşleşti") if difference is not None else "Karşılaştırılamadı"
    reason = ("Kullanıcının belirttiği aynı kapsam" if difference is not None else
              "Geçersiz satırlar kapsam dışında" if errors else "Karşılaştırılabilir kaynak toplamı girilmedi")
    file = {"hash": digest, "kind": kind, "sheet": sheet, "file": filename, "mode": mode, "at": now(),
            "inserted": inserted, "ignored": ignored, "errors": errors, "skipped": skipped, "totals": dict(totals),
            "source_total": source_total, "difference": difference, "comparison": status, "reason": reason,
            "scope": scope, "periods": periods, "parsed": len(rows)}
    state["files"].append(file)
    if kind == "services":
        state["service_scope"] = None
    return file


def records(state, kind):
    return [row for group in state[kind].values() for row in group["rows"]]


def findings(state):
    closures = defaultdict(list)
    for row in records(state, "closures"):
        closures[row["values"]["Abonelik"]].append(row)
    services = {row["values"]["Abonelik"]: row for row in records(state, "services")}
    output = []
    for row in records(state, "charges"):
        v = row["values"]
        sub, start, end = v["Abonelik"], v.get("Dönem Başlangıcı"), v.get("Dönem Bitişi")
        service = services.get(sub)
        candidates = closures[sub]
        confirmed = [c for c in candidates if normalized(c["values"]["Teyit"]) == "teyitli"
                     and c["values"].get("Kapanış Tarihi") and c["values"].get("Belge")]
        close = confirmed[0] if len({c["values"]["Kapanış Tarihi"] for c in confirmed}) == 1 else None
        closed = close["values"]["Kapanış Tarihi"] if close else None
        charge_type = next((name for name in TYPES if normalized(name) == normalized(v.get("Ücret Türü"))), TYPES[-1])
        checks = []
        if candidates or not (start and end):
            missing = []
            amount = None
            if not (start and end):
                missing.append("Hizmet dönemi eksik")
            if not close:
                missing.append("Teyitli kapanış tarihi veya belge eksik" if len(confirmed) < 2 else "Teyitli kapanış tarihleri çelişiyor")
            if missing:
                explanation = "Kapanış sonrası ücret kontrolü tamamlanamadı."
            elif end < closed:
                explanation = None
            elif start <= closed:
                explanation = "Hizmet dönemi kapanış tarihini kapsıyor. Kıst ücret koşullarını inceleyin."
            elif charge_type == TYPES[0] and v["Tutar"] > 0:
                explanation = "Aylık hizmet bedelinin tamamı kapanıştan sonraki döneme ait."
                amount = v["Tutar"]
            else:
                explanation = f"{charge_type} için ücret dayanağını ve tutarı inceleyin."
            if explanation:
                checks.append(("Kapanış sonrası ücret", explanation, amount, missing))
        scope = state["service_scope"]
        if scope and not service and start and end and scope["start"] <= start <= end <= scope["end"]:
            checks.append(("Hizmet listesi eşleşmesi", "Listeyle eşleşmedi. Hizmet kaydı kontrol edilmeli.", None, []))
        for check, explanation, amount, missing in checks:
            identifier = key(row["source"]["hash"], row["source"]["sheet"], row["number"], check)[:16]
            tracking = state["findings"].get(identifier, {})
            evidence = close or (candidates[0] if candidates else None)
            info = (evidence or service or {}).get("values", {})
            status = tracking.get("status", "Yeni")
            output.append({"id": identifier, "check": check, "sub": sub, "start": start, "end": end,
                           "description": explanation, "amount": amount, "missing": missing, "status": status,
                           "charge_type": charge_type, "row": row, "closure": evidence, "closed": closed,
                           "closure_candidates": candidates, "unit": info.get("Birim") or (service or {}).get("values", {}).get("Birim"),
                           "owner": tracking.get("owner") or info.get("Sorumlu"), "currency": v["Para Birimi"],
                           "tracking": tracking})
    return output
