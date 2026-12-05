import base64
import re

from core.parsing import (
    day,
    fingerprint,
    money,
    normalize_currency,
    read_file_detailed,
)
from core.workspace_core import log_audit_event, verify_mode
from storage import key, now

FIELDS = {
    "title": "Unvan",
    "account": "Cari kod",
    "tax_id": "Vergi numarası",
    "company": "Şirket",
    "date": "Kayıt tarihi",
    "doc_date": "Belge tarihi",
    "voucher": "Fiş numarası",
    "document": "Belge numarası",
    "debit": "Borç",
    "credit": "Alacak",
    "balance": "Bakiye",
    "amount": "İşlem tutarı",
    "currency": "Para birimi",
    "status": "İşlem durumu",
    "description": "Açıklama",
    "sequence": "Kayıt sırası",
    "opening": "Devir kaydı",
    "unit": "Birim",
    "assignee": "Mevcut sorumlu",
}
TYPES = {
    "movement": "İşlem hareketleri",
    "snapshot": "Dönem sonu bakiye listesi",
    "running": "Hareket bazında biriken bakiye",
}
MEASURES = {
    "net": "Borç/alacak net hareketi",
    "amount": "İşlem tutarı",
    "balance": "Bakiye",
}
GROUPS = {
    "title": "Unvan",
    "account": "Cari kod",
    "tax_id": "Vergi numarası",
    "both": "Vergi numarası ve cari kod",
}
TOTAL_MARKERS = {
    "toplam",
    "genel toplam",
    "ara toplam",
    "yekün",
    "grand total",
    "kapanış toplamı",
    "dönem toplamı",
    "bakiye toplamı",
}


def norm(value):
    value = str(value or "").strip().replace("I", "ı").replace("İ", "i")
    return " ".join(value.lower().split())


def required(spec):
    kind, measure = spec["kind"], spec["measure"]
    if kind not in TYPES or measure not in MEASURES or (kind == "movement") != (measure != "balance"):
        raise ValueError("Dosya türü ile tutar ölçüsü uyumlu olmalı.")
    date_field = spec["date_field"]
    if date_field not in ("date", "doc_date"):
        raise ValueError("Kayıt tarihi veya belge tarihi seçin.")
    return {
        "currency",
        date_field,
        *({"balance"} if measure == "balance" else {"debit", "credit"} if measure == "net" else {"amount"}),
    }


def read_payload(body):
    raw = base64.b64decode(body["data"], validate=True)
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("Dosya en fazla 10 MB olmalı.")
    name = str(body["name"]).replace("\\", "/").split("/")[-1]
    heading = int(body.get("heading", 1))
    delimiter = body.get("delimiter") or None
    pages, sheet, header, rows, meta = read_file_detailed(
        name, raw, body.get("sheet"), heading, delimiter=delimiter
    )
    return name, heading, pages, sheet, header, rows, fingerprint(raw), meta


def inspect(state, body, action):
    name, heading, pages, sheet, header, rows, digest, meta = read_payload(body)
    similar = [s["name"] for s in state["sources"].values() if s["digest"] == digest and s["sheet"] == sheet]
    if action == "preview":
        return {
            "name": name,
            "pages": pages,
            "sheet": sheet,
            "header": header,
            "meta": meta,
            "total_rows": len(rows),
            "duplicates": similar,
            "rows": [{"number": n, "raw": [str(v) if v is not None else "" for v in row]} for n, row, _ in rows[:8]],
        }
    spec = {k: body[k] for k in ("kind", "measure", "date_field")}
    mapping = body["mapping"]
    number_format = str(body.get("number_format") or "auto")
    date_format = str(body.get("date_format") or "auto")
    allow_rounding = bool(body.get("allow_rounding"))
    default_currency = str(body.get("default_currency") or "").strip().upper()

    required_fields = required(spec)
    if default_currency:
        default_currency = normalize_currency(default_currency)
        required_fields = required_fields - {"currency"}
    if not required_fields.issubset(mapping) or not ({"title", "account", "tax_id"} & mapping.keys()):
        raise ValueError("Seçilen veri türünün tarih, tutar, para birimi ve en az bir cari kimlik sütununu eşleştirin.")
    indices = list(mapping.values())
    if (
        any(k not in FIELDS for k in mapping)
        or any(type(v) is not int or not 0 <= v < len(header) for v in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("Her uygulama alanını farklı ve geçerli bir kaynak sütununa eşleştirin.")

    mapped_cols = set(mapping.values())
    valid, review, issues, excluded, blank_rows = [], [], [], [], []
    currency_all = set()

    for number, row, formula_missing in rows:
        if not any(v is not None and str(v).strip() for v in row):
            blank_rows.append(number)
            continue
        raw = [str(v) if v is not None else "" for v in row]
        fields = {k: row[i] for k, i in mapping.items() if i < len(row) and row[i] is not None and str(row[i]).strip()}
        if any(norm(fields.get(k)) in TOTAL_MARKERS for k in ("title", "account", "document", "description")):
            excluded.append(number)
            continue
        values = dict(fields)
        try:
            if isinstance(formula_missing, set):
                bad_formula = formula_missing & mapped_cols
                if bad_formula:
                    raise ValueError("Eşlenen sütunda önbellek değeri olmayan formül bulundu. Sayfayı değerler olarak kaydedin.")
            elif formula_missing:
                raise ValueError("Formül bulundu. Sayfayı değerler olarak kaydedin.")

            if "currency" not in fields and default_currency:
                fields["currency"] = default_currency
                values["currency"] = default_currency

            missing_req = required_fields - fields.keys()
            if missing_req:
                raise ValueError("Eksik alan: " + ", ".join(FIELDS[k] for k in sorted(missing_req)))
            if not ({"title", "account", "tax_id"} & fields.keys()):
                raise ValueError("Cari kimliği ve unvan boş.")

            for k, v in fields.items():
                try:
                    if k in ("date", "doc_date"):
                        values[k] = day(v, date_format=date_format)
                    elif k in ("amount", "balance", "credit", "debit"):
                        values[k] = money(v, number_format=number_format, allow_rounding=allow_rounding)
                    elif k == "currency":
                        values[k] = normalize_currency(v)
                        currency_all.add(values[k])
                    elif k == "sequence":
                        if not re.fullmatch(r"\d+", str(v).strip()):
                            raise ValueError("Sıra, negatif olmayan bir tamsayı olmalı.")
                        values[k] = int(v)
                    elif k in ("account", "tax_id", "voucher", "document") and isinstance(v, (int, float)):
                        if v != int(v) or len(str(int(v))) > 15:
                            raise ValueError("Kimlik sütununu Excel’de metin olarak saklayın.")
                        values[k] = str(int(v))
                    else:
                        values[k] = str(v).strip()
                except ValueError as exc:
                    raise ValueError(f"{FIELDS[k]} · {exc}") from exc

            row_id = key([digest, sheet, number, raw])
            valid.append({"row_id": row_id, "number": number, "values": values, "raw": raw})
        except ValueError as exc:
            err_msg = str(exc)
            entry = {"number": number, "error": err_msg, "raw": raw}
            if "Belirsiz" in err_msg or "yuvarlama" in err_msg:
                entry["severity"] = "review"
                review.append(entry)
            else:
                entry["severity"] = "reject"
            issues.append(entry)

    row_counts = {
        "total_data_rows": len(rows),
        "accepted": len(valid),
        "review_required": len(review),
        "rejected": len(issues) - len(review),
        "excluded_totals": len(excluded),
        "blank_rows": len(blank_rows),
    }
    result = {
        "valid": len(valid),
        "review": review,
        "issues": issues,
        "excluded": excluded,
        "blank_rows": blank_rows,
        "row_counts": row_counts,
        "meta": meta,
    }
    if action == "validate":
        return result
    if not valid:
        raise ValueError("Aktarılabilecek geçerli satır yok.")
    if issues and not body.get("allow_partial"):
        raise ValueError("Önce sorunlu satırları düzeltin veya kısmi aktarımı onaylayın.")
    mode_label = "Örnek veri" if body.get("example") else "Gerçek veri"
    verify_mode(state, mode_label)
    if state["sources"] and any(s["mode"] != mode_label for s in state["sources"].values()):
        raise ValueError("Örnek ve gerçek veriler için ayrı veritabanı kullanın.")
    identifier = key([digest, sheet, heading, spec, mapping, number_format, date_format, allow_rounding, default_currency])
    if identifier in state["sources"]:
        state["sources"][identifier].setdefault("content", body["data"])
        return {"id": identifier, "duplicate": True, "row_counts": row_counts}
    source = {
        "id": identifier,
        "name": name,
        "at": now(),
        "mode": mode_label,
        "sheet": sheet,
        "header": header,
        "heading": heading,
        "spec": spec,
        "mapping": mapping,
        "format_options": {
            "number_format": number_format,
            "date_format": date_format,
            "allow_rounding": allow_rounding,
            "default_currency": default_currency,
        },
        "meta": meta,
        "digest": digest,
        "rows": valid,
        "issues": issues,
        "review": review,
        "excluded": excluded,
        "blank_rows": blank_rows,
        "row_counts": row_counts,
        "currencies": sorted(currency_all),
        "content": body["data"],
    }
    state["sources"][identifier] = source
    log_audit_event(
        state,
        body.get("actor", "kullanici"),
        "source",
        identifier,
        "içe_aktarıldı",
        detail=f"{name} ({sheet}) · {len(valid)} kabul, {len(issues)} sorun, {len(excluded)} toplam satırı",
    )
    return {"id": identifier, "duplicate": False, "row_counts": row_counts}


def metadata(source):
    return {
        **{k: v for k, v in source.items() if k not in ("rows", "issues", "content", "review")},
        "valid": len(source["rows"]),
        "original": bool(source.get("content")),
        "issues": [{k: i[k] for k in ("number", "error")} for i in source["issues"]],
    }
