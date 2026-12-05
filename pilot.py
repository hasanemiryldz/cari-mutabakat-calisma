"""Repeat-charge analysis, reproducible evidence exports, and measured pilot time."""

import base64
from collections import defaultdict
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
from zipfile import ZIP_DEFLATED, ZipFile

from file_reader import fingerprint
from service.api import view
from sources import norm
from storage import key, now
from tracking import detail, run_of
from workspace import desk, get, return_view, text, workspace_mode


def recurring(state, findings=None):
    """Count observed calendar months per exact subscription, closure and currency."""
    if findings is None:
        findings = view(state)["findings"]
    grouped = defaultdict(list)
    for finding in findings:
        start, end = finding["start"], finding["end"]
        if (finding["check"] != "Kapanış sonrası ücret" or not finding["amount"] or not finding["closed"]
                or finding["status"] == "Geçerli ücret" or not start or not end or start[:7] != end[:7]):
            continue
        grouped[(finding["sub"], finding["closed"], finding["currency"])].append(finding)
    returns = desk(state)["returns"]
    result = []
    for (sub, closed, currency), items in grouped.items():
        months = sorted({f["start"][:7] for f in items})
        if len(months) < 2:
            continue
        items.sort(key=lambda f: (f["start"], f["id"]))
        first_claim = min((returns[f["case"]]["date"] for f in items if f["case"]), default="")
        evidence = [{
            "id": f["id"], "month": f["start"][:7], "amount": f["amount"], "case": f["case"],
            "invoice": f["row"]["values"]["Fatura No"], "source": f["row"]["source"],
            "billed_after_claim": bool(first_claim and f["row"]["values"]["Fatura Tarihi"] > first_claim),
        } for f in items]
        result.append({"id": key([sub, closed, currency]), "sub": sub, "closed": closed, "currency": currency,
                       "months": months, "evidence": evidence, "amount": sum(f["amount"] for f in items),
                       "unclaimed": sum(f["amount"] for f in items if not f["case"]),
                       "after_claim_count": sum(f["billed_after_claim"] for f in evidence)})
    return sorted(result, key=lambda item: (-len(item["months"]), item["currency"], -item["amount"], item["sub"]))


def duration(body, name):
    value = str(body.get(name, "")).strip()
    if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 86400:
        raise ValueError("Ölçülen süreyi 1–86400 arasında tam saniye olarak girin.")
    return int(value)


def record_measurement(state, body):
    month = str(body.get("period", ""))
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", month) or int(month[:4]) == 0:
        raise ValueError("Ölçüm için geçerli bir dönem seçin.")
    if body.get("confirmed") is not True:
        raise ValueError("Aynı iş, veri kapsamı ve başlangıç/bitiş ölçütünün kullanıldığını onaylayın.")
    label = text(body, "name", True, 120)
    old, current = duration(body, "baseline_seconds"), duration(body, "product_seconds")
    measurements = desk(state)["measurements"]
    identifier = key([month, norm(label)])
    if identifier in measurements:
        raise ValueError("Bu dönem ve iş için ölçüm zaten kayıtlı. Aynı karşılaştırma iki kez sayılmaz.")
    record = {"id": identifier, "period": month, "name": label, "baseline_seconds": old, "product_seconds": current,
              "delta_seconds": old - current, "note": text(body, "note", True, 400), "at": now()}
    measurements[identifier] = record
    return record


def measurement_report(state):
    records = sorted(desk(state)["measurements"].values(), key=lambda r: (r["period"], r["at"]), reverse=True)
    return {"count": len(records), "delta_seconds": sum(r["delta_seconds"] for r in records) if records else None,
            "rows": records}


def format_amount(value, currency):
    if value is None:
        return "Belirlenmedi"
    whole, cents = divmod(abs(value), 100)
    return f"{'-' if value < 0 else ''}{whole:,}".replace(",", ".") + f",{cents:02d} {currency}"


def audit_snapshot(state, body):
    kind, identifier = body.get("kind"), body.get("id")
    service_data = state.get("service") or {}
    documents = desk(state)["documents"]
    returns = desk(state)["returns"]
    claim, finding, accounting, corrective, sources = None, None, None, None, []

    def add(role, item, reference=None):
        item = item or {}
        sources.append({"role": role, "name": item.get("name") or (reference or {}).get("file", ""),
                        "reference": reference, "sha256": item.get("digest") or (reference or {}).get("hash"),
                        "content": item.get("content") or item.get("data")})

    def capture_run(run_id, finding_id, prefix=""):
        run = run_of(state, run_id)
        result = detail(state, {"run": run_id, "id": finding_id})
        for role, rows in result["sources"].items():
            source = state["sources"][run[role]]
            add(prefix + role.upper(), source, {"file": rows["name"], "sheet": rows["sheet"],
                                                "rows": [r["number"] for r in rows["rows"]]})
        for entry in result["evidence"]:
            add("Mutabakat takip eki", state["evidence"].get(entry["id"]))
        return {"run": run["id"], "rules": run["spec"], "at": run["at"], **result}

    if kind == "returns":
        claim = return_view(get(desk(state), "returns", identifier))
    if kind == "service" or (claim and claim.get("service")):
        service_id = identifier if kind == "service" else claim["service"]
        finding = next((f for f in view(state)["findings"] if f["id"] == service_id), None)
        if finding is None:
            raise ValueError("Hizmet bulgusu bulunamadı.")
        if not claim and finding["case"]:
            claim = return_view(returns[finding["case"]])
        for role, row in (("Ücret satırı", finding["row"]), ("Kapanış satırı", finding["closure"])):
            if row:
                ref = row["source"]
                add(role, service_data.get("originals", {}).get(ref["hash"]), ref)
        if finding["evidence"]:
            add("Kullanıcının doğruladığı kapanış belgesi", documents.get(finding["evidence"]["id"]))
    if kind == "accounting" or (claim and claim.get("accounting")):
        link = f'{body.get("run", "")}:{identifier}' if kind == "accounting" else claim["accounting"]
        run, _, row = link.partition(":")
        accounting = capture_run(run, row)
        if not claim and accounting["case"]:
            claim = return_view(returns[accounting["case"]])
        tracking = accounting["tracking"]
        if str(tracking.get("verification", "")).startswith("Sonraki veride farkın kapandığı"):
            newer = run_of(state, tracking["candidate"])
            old_row = accounting["row"]
            matching = next((r for r in newer["results"] if all(r[k] == old_row[k] for k in ("token", "period", "currency"))), None)
            if matching:
                corrective = capture_run(newer["id"], matching["id"], "Doğrulama kaynağı ")
    if not (claim or finding or accounting):
        raise ValueError("Kanıt paketi için kayıt seçin.")
    if claim:
        for receipt in claim["receipts"]:
            add("Gerçekleşme belgesi", documents.get(receipt["document"]), {"receipt_id": receipt["id"]})
    snapshot = {"format": "muhasebe-kanit-paketi", "version": 1, "generated_at": now(),
                "mode": workspace_mode(state) or "Veri yok", "kind": kind, "id": identifier,
                "finding": finding, "accounting": accounting, "verified_followup": corrective, "claim": claim}
    return snapshot, sources


def evidence_bundle(state, body):
    snapshot, evidence = audit_snapshot(state, body)
    include = body.get("include_originals") is True
    output = BytesIO()
    evidence_list, files, byte_count = [], {}, 0
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for item in evidence:
            raw = base64.b64decode(item["content"], validate=True) if item["content"] else None
            digest = fingerprint(raw) if raw is not None else None
            known = item["sha256"]
            path = ""
            if include and raw is not None and (not known or known == digest):
                if digest not in files:
                    byte_count += len(raw)
                    if byte_count > 40 * 1024 * 1024:
                        raise ValueError("Özgün dosyalar 40 MB sınırını aşıyor. Paketi özgün dosyalar olmadan indirin.")
                    name = PurePosixPath(item["name"].replace("\\", "/")).name
                    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:120] or "dosya"
                    path = f"ozgun/{digest[:20]}-{safe_name}"
                    files[digest] = path
                    archive.writestr(path, raw)
                path = files[digest]
            status = ("Özgün dosya arşivde bulunamadı" if raw is None else
                      "Kaynak parmak izi uyuşmuyor" if known and known != digest else
                      "Pakette" if path else "Kullanıcı özgün dosyayı seçmedi")
            evidence_list.append({k: v for k, v in item.items() if k != "content"} |
                                 {"sha256": known or digest, "archive_path": path or None, "status": status})
        snapshot["evidence"] = evidence_list
        snapshot["includes_originals"] = include
        payload = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
        summary = [
            "Muhasebe Çalışma Alanı | Kanıt dosyası",
            f'Veri türü: {snapshot["mode"]}',
            f'Üretim: {snapshot["generated_at"]}',
            f'Kayıt: {snapshot["id"]}',
            "Kuruş tutarları kanit.json dosyasında tam sayı olarak saklanır.",
            "Manifest dosya bütünlüğünü kontrol etmek içindir. Elektronik imza değildir.",
        ]
        finding, claim, accounting = (snapshot[k] for k in ("finding", "claim", "accounting"))
        if finding:
            summary += [f'Abonelik: {finding["sub"]} | {finding["start"]} – {finding["end"]}', finding["description"],
                        "İncelemeye konu: "+format_amount(finding["amount"], finding["currency"])]
        if accounting:
            row = accounting["row"]
            summary += [f'Mutabakat: {row["title"]} | {row["period"]} | {row["result"]}',
                        "Fark: "+format_amount(row["delta"], row["currency"])]
        if claim:
            for title, field in (("Talep", "asked"), ("Kabul", "accepted"), ("Nakit iade", "cash"),
                                 ("Faturadan düşüm", "offset"), ("İade faturası", "credit_note"), ("Kalan", "remaining")):
                summary.append(f"{title}: "+format_amount(claim[field], claim["currency"]))
        summary.extend(f'{e["role"]}: {e["name"]} | {e["status"]}' for e in evidence_list)
        summary_bytes = ("\n".join(summary)+"\n").encode("utf-8")
        archive.writestr("OZET.txt", summary_bytes)
        archive.writestr("kanit.json", payload)
        integrity = [(fingerprint(summary_bytes), "OZET.txt"), (fingerprint(payload), "kanit.json"), *files.items()]
        archive.writestr("SHA256SUMS.txt", "".join(f"{digest}  {path}\n" for digest, path in integrity))
    return output.getvalue()
