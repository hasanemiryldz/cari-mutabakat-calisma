"""Phase 2B: Constrained Report Studio (RaporSpec schema, Turkish NL parser, row funnel, working-paper Excel).

All filtering and aggregation happen deterministically in Python with integer kuruş.
No eval, no arbitrary code execution. Layout is configurable via rapor_duzeni.json.
"""

from calendar import monthrange
from collections import defaultdict
from datetime import date
from io import BytesIO
import json
from pathlib import Path
import re
import xlsxwriter

from assistant import _log_audit, normalize_tr_number_to_kurus
from control import MATCH, SINGLE, STATUSES
from explainer import (
    UNEXPLAINED_ADVISORY,
    explain_run,
    fmt_kurus,
    guess_mapping,
    period_rollover,
)
from file_reader import day, money
from sources import FIELDS, norm, read_payload, required
from storage import key, now

ROOT = Path(__file__).resolve().parent
LAYOUT_PATH = ROOT / "rapor_duzeni.json"

ALLOWED_SPEC_KEYS = {
    "sources",
    "period_start",
    "period_end",
    "company",
    "include_parties",
    "exclude_parties",
    "currency",
    "min_amount_kurus",
    "max_amount_kurus",
    "amount_mode",
    "doc_types",
    "statuses",
    "include_opening",
    "group_by",
    "sort_by",
    "sort_dir",
    "top_n",
    "aging_buckets",
    "report_type",
    "title",
}

REPORT_TYPES = {
    "fark_listesi": "Fark Listesi",
    "cari_ozet": "Cari Özet",
    "hareket_dokumu": "Hareket Dökümü",
    "yaslandirma": "Yaşlandırma (Açık ve Açıklanamayan Fark)",
    "serbest_dokum": "Serbest Kısıtlı Döküm",
    "ay_devri": "Ay Devri Özeti",
}

GROUP_BY_OPTIONS = {"cari", "ay", "para_birimi", "belge", "none"}
SORT_BY_OPTIONS = {"abs_delta", "delta", "amount", "date", "title"}
SORT_DIR_OPTIONS = {"desc", "asc"}
AMOUNT_MODES = {"abs", "signed"}
OPENING_MODES = {"include", "exclude", "all"}

TR_MONTHS = {
    "ocak": 1, "şubat": 2, "subat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "mayis": 5,
    "haziran": 6, "temmuz": 7, "ağustos": 8, "agustos": 8, "eylül": 9, "eylul": 9,
    "ekim": 10, "kasım": 11, "kasim": 11, "aralık": 12, "aralik": 12,
}


def load_layout(path=None):
    p = Path(path) if path else LAYOUT_PATH
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {
        "sheets": {
            "summary": "Özet", "detail": "Detay", "party_summary": "Cari Özet",
            "excluded": "Elenen Satırlar", "constraints": "Kısıtlar ve Varsayımlar", "warnings": "Uyarılar",
        },
        "detail_columns": [
            {"key": "token", "label": "Cari kodu"}, {"key": "title", "label": "Unvan"},
            {"key": "document", "label": "Belge no"}, {"key": "date", "label": "Tarih"},
            {"key": "a_amount", "label": "A tutarı"}, {"key": "b_amount", "label": "B tutarı"},
            {"key": "delta", "label": "Fark"}, {"key": "currency", "label": "Para birimi"},
            {"key": "status", "label": "Durum"}, {"key": "reason", "label": "Olası neden"},
            {"key": "source_ref", "label": "Kaynak satır"},
        ],
        "footer": "Muhasebe Çalışma Alanı · Sayfa &P / &N",
    }


# ---------------------------------------------------------------------------
# 2B.1 Temporary Source Management
# ---------------------------------------------------------------------------

def upload_temp_source(state, body):
    """Parse an uploaded CSV/XLSX into ephemeral state['temp_sources'] using existing limits (10 MB, 50k rows)."""
    name, heading, pages, sheet, header, rows, digest = read_payload(body)
    # Check if a saved template matches this header
    mapping = body.get("mapping")
    spec = body.get("spec")
    template_used = ""
    if not mapping:
        for tpl in state.get("templates", {}).values():
            for role_tpl in (tpl.get("roles") or {}).values():
                if role_tpl.get("header") == header and role_tpl.get("heading") == heading:
                    mapping = dict(role_tpl["mapping"])
                    spec = dict(role_tpl["spec"])
                    template_used = tpl["name"]
                    break
            if mapping:
                break
    if not mapping:
        mapping = guess_mapping(header)
    if not spec:
        if "debit" in mapping and "credit" in mapping:
            kind, measure = "movement", "net"
        elif "amount" in mapping:
            kind, measure = "movement", "amount"
        elif "balance" in mapping:
            kind, measure = "snapshot", "balance"
        else:
            kind, measure = "movement", "net"
        date_field = "date" if "date" in mapping else ("doc_date" if "doc_date" in mapping else "date")
        spec = {"kind": kind, "measure": measure, "date_field": date_field}

    req_fields = required(spec)
    valid, issues, excluded = [], [], []
    currencies = set()
    for number, row, formula in rows:
        if not any(v is not None and str(v).strip() for v in row):
            continue
        raw = [str(v) if v is not None else "" for v in row]
        fields = {k: row[i] for k, i in mapping.items() if i < len(row) and row[i] is not None and str(row[i]).strip()}
        if any(norm(fields.get(k)) in {"toplam", "genel toplam", "ara toplam", "yekün", "grand total"} for k in ("title", "account", "document", "description")):
            excluded.append(number)
            continue
        values = dict(fields)
        try:
            if formula:
                raise ValueError("Formül bulundu.")
            if req_fields - fields.keys():
                raise ValueError("Eksik alan: " + ", ".join(FIELDS[k] for k in sorted(req_fields - fields.keys())))
            for k, v in fields.items():
                if k in ("date", "doc_date"):
                    values[k] = day(v)
                elif k in ("amount", "balance", "credit", "debit"):
                    values[k] = money(v)
                elif k == "currency":
                    code = str(v).strip().upper()
                    values[k] = {"TL": "TRY", "₺": "TRY"}.get(code, code)
                    currencies.add(values[k])
                elif k in ("account", "tax_id", "voucher", "document") and isinstance(v, (int, float)):
                    values[k] = str(int(v))
                else:
                    values[k] = str(v).strip()
            valid.append({"number": number, "values": values, "raw": raw})
        except ValueError as exc:
            issues.append({"number": number, "error": str(exc), "raw": raw})

    if not valid:
        raise ValueError("Geçici kaynakta okunabilir geçerli satır bulunamadı.")

    tid = "temp-" + key([digest, sheet, heading, now()])[:12]
    src = {
        "id": tid,
        "name": name,
        "at": now(),
        "temporary": True,
        "sheet": sheet,
        "pages": pages,
        "header": header,
        "heading": heading,
        "spec": spec,
        "mapping": mapping,
        "digest": digest,
        "rows": valid,
        "issues": issues,
        "excluded": excluded,
        "currencies": sorted(currencies),
        "content": body.get("data", ""),
        "template_used": template_used,
    }
    state.setdefault("temp_sources", {})[tid] = src
    _log_audit(state, "studio_upload_temp", {"name": name, "rows": len(valid)}, f"Geçici kaynak yüklendi: {tid}")
    return {
        "id": tid, "name": name, "sheet": sheet, "valid": len(valid), "issues": len(issues),
        "currencies": sorted(currencies), "mapping": mapping, "spec": spec, "template_used": template_used,
        "preview": [{"number": r["number"], "values": r["values"]} for r in valid[:5]],
    }


def save_temp_to_workspace(state, temp_id, example=True):
    temp = (state.get("temp_sources") or {}).get(temp_id)
    if not temp:
        raise ValueError("Geçici kaynak bulunamadı.")
    perm_id = key([temp["digest"], temp["sheet"], temp["heading"], temp["spec"], temp["mapping"]])
    perm = {k: v for k, v in temp.items() if k not in ("temporary", "template_used")}
    perm["id"] = perm_id
    perm["mode"] = "Örnek veri" if example else "Gerçek veri"
    state["sources"][perm_id] = perm
    _log_audit(state, "studio_save_temp", {"temp_id": temp_id, "perm_id": perm_id}, "Kalıcı çalışma alanına kaydedildi", approved=True)
    return {"id": perm_id, "name": perm["name"]}


def delete_temp_source(state, temp_id):
    removed = (state.get("temp_sources") or {}).pop(temp_id, None)
    if not removed:
        raise ValueError("Geçici kaynak bulunamadı.")
    _log_audit(state, "studio_delete_temp", {"temp_id": temp_id}, "Geçici kaynak silindi")
    return {"deleted": temp_id}


# ---------------------------------------------------------------------------
# 2B.2 Strict RaporSpec Validation & Turkish NL Constraint Parser
# ---------------------------------------------------------------------------

def validate_spec(raw_spec):
    """Strictly validate RaporSpec JSON. Reject unknown keys and invalid values."""
    if not isinstance(raw_spec, dict):
        raise ValueError("RaporSpec bir JSON nesnesi olmalı.")
    unknown = set(raw_spec.keys()) - ALLOWED_SPEC_KEYS
    if unknown:
        raise ValueError("Şema dışı alan reddedildi: " + ", ".join(sorted(unknown)))

    spec = {
        "sources": list(raw_spec.get("sources") or []),
        "period_start": "",
        "period_end": "",
        "company": str(raw_spec.get("company") or "").strip(),
        "include_parties": [str(x).strip() for x in (raw_spec.get("include_parties") or []) if str(x).strip()],
        "exclude_parties": [str(x).strip() for x in (raw_spec.get("exclude_parties") or []) if str(x).strip()],
        "currency": str(raw_spec.get("currency") or "").strip().upper(),
        "min_amount_kurus": None,
        "max_amount_kurus": None,
        "amount_mode": str(raw_spec.get("amount_mode") or "abs").strip().lower(),
        "doc_types": [str(x).strip().upper() for x in (raw_spec.get("doc_types") or []) if str(x).strip()],
        "statuses": [str(x).strip() for x in (raw_spec.get("statuses") or []) if str(x).strip()],
        "include_opening": str(raw_spec.get("include_opening") or "exclude").strip().lower(),
        "group_by": str(raw_spec.get("group_by") or "none").strip().lower(),
        "sort_by": str(raw_spec.get("sort_by") or "abs_delta").strip().lower(),
        "sort_dir": str(raw_spec.get("sort_dir") or "desc").strip().lower(),
        "top_n": None,
        "aging_buckets": [30, 60, 90],
        "report_type": str(raw_spec.get("report_type") or "fark_listesi").strip().lower(),
        "title": str(raw_spec.get("title") or "").strip(),
    }

    if raw_spec.get("period_start"):
        spec["period_start"] = day(raw_spec["period_start"])
    if raw_spec.get("period_end"):
        spec["period_end"] = day(raw_spec["period_end"])
    if spec["period_start"] and spec["period_end"] and spec["period_start"] > spec["period_end"]:
        raise ValueError("Dönem başlangıcı bitişinden sonra olamaz.")

    if spec["currency"]:
        spec["currency"] = {"TL": "TRY", "₺": "TRY"}.get(spec["currency"], spec["currency"])
        if not re.fullmatch(r"[A-Z]{3}", spec["currency"]):
            raise ValueError("Geçersiz para birimi kodu.")

    for bound in ("min_amount_kurus", "max_amount_kurus"):
        val = raw_spec.get(bound)
        if val is not None and val != "":
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"{bound} tam sayı kuruş olmalı.")
            spec[bound] = val

    if spec["amount_mode"] not in AMOUNT_MODES:
        raise ValueError("amount_mode yalnızca 'abs' veya 'signed' olabilir.")
    if spec["include_opening"] not in OPENING_MODES:
        raise ValueError("include_opening yalnızca 'include', 'exclude' veya 'all' olabilir.")
    if spec["group_by"] not in GROUP_BY_OPTIONS:
        raise ValueError("Geçersiz group_by değeri.")
    if spec["sort_by"] not in SORT_BY_OPTIONS:
        raise ValueError("Geçersiz sort_by değeri.")
    if spec["sort_dir"] not in SORT_DIR_OPTIONS:
        raise ValueError("Geçersiz sort_dir değeri.")
    if spec["report_type"] not in REPORT_TYPES:
        raise ValueError("Geçersiz report_type değeri.")

    if raw_spec.get("top_n") is not None and raw_spec.get("top_n") != "":
        tn = raw_spec["top_n"]
        if isinstance(tn, bool) or not isinstance(tn, int) or tn < 1 or tn > 5000:
            raise ValueError("top_n 1 ile 5000 arasında tam sayı olmalı.")
        spec["top_n"] = tn

    if raw_spec.get("aging_buckets") is not None:
        ab = raw_spec["aging_buckets"]
        if not isinstance(ab, list) or not ab or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in ab):
            raise ValueError("aging_buckets pozitif tam sayı listesi olmalı.")
        spec["aging_buckets"] = sorted(set(ab))

    return spec


def parse_turkish_constraints(text, default_year=2026, default_source=None):
    """Deterministically translate natural Turkish report constraints into validated RaporSpec + visible assumptions."""
    raw = str(text or "").strip()
    low = norm(raw)
    assumptions = []
    clarifying_question = ""

    spec = {
        "sources": [default_source] if default_source else [],
        "report_type": "fark_listesi",
        "include_opening": "exclude",
        "amount_mode": "abs",
        "group_by": "none",
        "sort_by": "abs_delta",
        "sort_dir": "desc",
    }

    # 1. Explicit date range: DD.MM.YYYY - DD.MM.YYYY or YYYY-MM-DD - YYYY-MM-DD
    rng = re.search(r"(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\s*[-–]\s*(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})", raw)
    if rng:
        spec["period_start"] = day(rng.group(1))
        spec["period_end"] = day(rng.group(2))
    else:
        # Month name (e.g. "Ekim", "Ekim 2026", "Ekim ayında")
        year_match = re.search(r"\b(20\d{2})\b", raw)
        yr = int(year_match.group(1)) if year_match else default_year
        for m_name, m_num in TR_MONTHS.items():
            if re.search(rf"\b{m_name}(?:da|de|ta|te| ayı| ayi| ayında| ayinda| dönemi| donemi)?\b", low):
                last_day = monthrange(yr, m_num)[1]
                spec["period_start"] = f"{yr:04d}-{m_num:02d}-01"
                spec["period_end"] = f"{yr:04d}-{m_num:02d}-{last_day:02d}"
                if not year_match:
                    assumptions.append(
                        f"'{m_name.capitalize()}' ifadesini 01.{m_num:02d}.{yr}–{last_day:02d}.{m_num:02d}.{yr} olarak varsaydım."
                    )
                break

    # 2. Currency
    cur_m = re.search(r"\b(TRY|EUR|USD|GBP)\b", raw, re.IGNORECASE)
    if cur_m:
        spec["currency"] = cur_m.group(1).upper()
    elif re.search(r"\b(?:sadece|yalnızca|yalnizca)\s+tl\b", low):
        spec["currency"] = "TRY"

    # 3. Amount threshold ("5.000 TL üzeri", "10.000 TL üstü", "1.000 TL altı", "işaretli")
    if "işaretli" in low or "isaretli" in low:
        spec["amount_mode"] = "signed"

    min_m = re.search(r"(-?\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|-?\d+(?:,\d{1,2})?)\s*(?:TL|TRY|EUR|USD|₺)?\s*(?:üzeri|uzeri|üstü|ustu|ve üzeri|ve ustu|fazla|büyük|buyuk)", raw, re.IGNORECASE)
    if min_m:
        k = normalize_tr_number_to_kurus(min_m.group(1))
        if k is not None:
            spec["min_amount_kurus"] = k

    max_m = re.search(r"(-?\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|-?\d+(?:,\d{1,2})?)\s*(?:TL|TRY|EUR|USD|₺)?\s*(?:altı|alti|ve altı|ve alti|az|küçük|kucuk)", raw, re.IGNORECASE)
    if max_m:
        k = normalize_tr_number_to_kurus(max_m.group(1))
        if k is not None:
            spec["max_amount_kurus"] = k

    # 4. Exclude parties ("Mavi AŞ hariç", "00103 hariç")
    exc_parties = []
    for em in re.finditer(r"([A-Za-zÇĞİÖŞÜçğıöşü0-9.\- ]{2,40}?)\s+hariç\b", raw, re.IGNORECASE):
        cand = em.group(1).strip(" ,.;:")
        # Take segment after last comma if comma-separated
        if "," in cand:
            cand = cand.rsplit(",", 1)[-1].strip()
        if norm(cand) in {"devir", "devirler", "devir kayıtları", "devir kayitlari", "açılış", "acilis"}:
            spec["include_opening"] = "exclude"
        elif cand:
            exc_parties.append(cand)
    if exc_parties:
        spec["exclude_parties"] = exc_parties

    # 5. Include parties ("sadece Alfa AŞ", "yalnızca 00103")
    inc_m = re.search(r"\b(?:sadece|yalnızca|yalnizca)\s+([A-Za-zÇĞİÖŞÜçğıöşü0-9.\- ]{2,40}?)(?:,|\.|için|icin|carisi|hesabı|hesabi|$)", raw, re.IGNORECASE)
    if inc_m:
        cand = inc_m.group(1).strip(" ,.;:")
        if norm(cand) not in {"tl", "try", "eur", "usd", "gbp", "fatura", "faturalar", "tahsilat", "tahsilatlar", "açık", "acik"}:
            spec["include_parties"] = [cand]

    # 6. Opening records
    if re.search(r"\bdevir(?:ler| kayıtları| kayitlari)?\s+dahil\b", low):
        spec["include_opening"] = "include"
    elif re.search(r"\bdevir(?:ler| kayıtları| kayitlari)?\s+hariç\b", low):
        spec["include_opening"] = "exclude"

    # 7. Document types
    dtypes = []
    if re.search(r"\b(fatura|ftr)\b", low):
        dtypes.append("FTR")
    if re.search(r"\b(tahsilat|tah)\b", low):
        dtypes.append("TAH")
    if re.search(r"\b(iade|iad)\b", low):
        dtypes.append("IAD")
    if dtypes:
        spec["doc_types"] = dtypes

    # 8. Top N ("ilk 10", "en büyük 5")
    top_m = re.search(r"\b(?:ilk|en\s+büyük|en\s+buyuk|top)\s+(\d{1,3})\b", low)
    if top_m:
        spec["top_n"] = int(top_m.group(1))

    # 9. Report type & grouping
    if "yaşlandırma" in low or "yaslandirma" in low:
        spec["report_type"] = "yaslandirma"
        spec["group_by"] = "cari"
    elif "ay devri" in low or "dönem devri" in low or "donem devri" in low:
        spec["report_type"] = "ay_devri"
        spec["group_by"] = "cari"
    elif "hareket dökümü" in low or "hareket dokumu" in low or "serbest döküm" in low or "serbest dokum" in low:
        spec["report_type"] = "serbest_dokum" if default_source and str(default_source).startswith("temp-") else "hareket_dokumu"
    elif "cari bazında" in low or "cari bazinda" in low or "cari özet" in low or "cari ozet" in low:
        spec["report_type"] = "cari_ozet"
        spec["group_by"] = "cari"
    elif default_source and str(default_source).startswith("temp-"):
        spec["report_type"] = "serbest_dokum"

    if "ay bazında" in low or "ay bazinda" in low:
        spec["group_by"] = "ay"
    elif "para birimi bazında" in low or "para birimi bazinda" in low:
        spec["group_by"] = "para_birimi"
    elif "belge bazında" in low or "belge bazinda" in low:
        spec["group_by"] = "belge"

    # 10. Sorting
    if "tarihe göre" in low or "tarihe gore" in low:
        spec["sort_by"] = "date"
    elif "unvana göre" in low or "unvana gore" in low or "alfabetik" in low:
        spec["sort_by"] = "title"
        spec["sort_dir"] = "asc"
    if "artan" in low or "küçükten büyüğe" in low or "kucukten buyuge" in low:
        spec["sort_dir"] = "asc"

    # Default period & currency notes
    if not spec.get("period_start") and not spec.get("period_end"):
        assumptions.append("Dönem belirtilmedi; tüm dönemler dahil edildi.")
    if not spec.get("currency"):
        assumptions.append("Para birimi belirtilmedi; her para birimi ayrı ayrı hesaplanır ve asla toplanmaz.")

    validated = validate_spec(spec)
    return {
        "spec": validated,
        "assumptions": assumptions,
        "clarifying_question": clarifying_question,
        "human_summary": describe_spec_turkish(validated),
    }


def describe_spec_turkish(spec):
    lines = [f"Rapor türü: {REPORT_TYPES.get(spec['report_type'], spec['report_type'])}"]
    if spec["period_start"] or spec["period_end"]:
        lines.append(f"Dönem: {spec['period_start'] or 'Açık'} – {spec['period_end'] or 'Açık'}")
    else:
        lines.append("Dönem: Tümü")
    if spec["company"]:
        lines.append(f"Şirket: {spec['company']}")
    if spec["currency"]:
        lines.append(f"Para birimi: {spec['currency']}")
    else:
        lines.append("Para birimi: Tümü (ayrı ayrı)")
    if spec["include_parties"]:
        lines.append("Dahil cariler: " + ", ".join(spec["include_parties"]))
    if spec["exclude_parties"]:
        lines.append("Hariç cariler: " + ", ".join(spec["exclude_parties"]))
    if spec["min_amount_kurus"] is not None:
        lines.append(f"En az tutar ({'mutlak' if spec['amount_mode'] == 'abs' else 'işaretli'}): {fmt_kurus(spec['min_amount_kurus'])}")
    if spec["max_amount_kurus"] is not None:
        lines.append(f"En fazla tutar ({'mutlak' if spec['amount_mode'] == 'abs' else 'işaretli'}): {fmt_kurus(spec['max_amount_kurus'])}")
    if spec["doc_types"]:
        lines.append("Belge türleri: " + ", ".join(spec["doc_types"]))
    lines.append("Devir kayıtları: " + {"exclude": "Hariç", "include": "Dahil", "all": "Tümü"}[spec["include_opening"]])
    if spec["group_by"] != "none":
        lines.append(f"Gruplama: {spec['group_by']}")
    if spec["top_n"]:
        lines.append(f"İlk N kayıt: {spec['top_n']}")
    return lines


# ---------------------------------------------------------------------------
# 2B.4 + 2B.5 + 2B.6 Deterministic Report Builder & Row Funnel
# ---------------------------------------------------------------------------

def _load_records_for_spec(state, spec):
    """Collect unified record list from either temporary/single source or latest reconciliation run."""
    sources_used = []
    warnings = []
    records = []

    src_ids = spec.get("sources") or []
    temp_sources = state.get("temp_sources") or {}

    # Case A: Single file / temporary source mode
    if src_ids and any(sid in temp_sources or sid in state.get("sources", {}) for sid in src_ids):
        for sid in src_ids:
            src = temp_sources.get(sid) or state["sources"].get(sid)
            if not src:
                continue
            sources_used.append(src["name"])
            df = src["spec"]["date_field"]
            measure = src["spec"]["measure"]
            for r in src["rows"]:
                v = r["values"]
                if measure == "net":
                    amt = (v.get("debit") or 0) - (v.get("credit") or 0)
                else:
                    amt = v.get(measure) or 0
                is_open = norm(v.get("opening")) in {"evet", "devir", "açılış", "1", "yes"}
                records.append({
                    "token": str(v.get("account") or v.get("tax_id") or v.get("title") or ""),
                    "title": str(v.get("title") or v.get("account") or ""),
                    "company": str(v.get("company") or ""),
                    "document": str(v.get("document") or v.get("voucher") or ""),
                    "date": str(v.get(df) or ""),
                    "a_amount": amt,
                    "b_amount": None,
                    "delta": amt,
                    "currency": str(v.get("currency") or "TRY"),
                    "status": str(v.get("status") or "—"),
                    "reason": str(v.get("description") or ""),
                    "source_ref": f"{src['name']} / satır {r['number']}",
                    "is_opening": is_open,
                })
        return records, sources_used, warnings, ""

    # Case B: Reconciliation run mode
    if not state.get("runs"):
        raise ValueError("Rapor oluşturmak için önce bir dosya ekleyin veya mutabakat çalıştırın.")
    run = list(state["runs"].values())[-1]
    src_a = state["sources"].get(run["a"])
    src_b = state["sources"].get(run["b"]) if run.get("b") else None
    if src_a:
        sources_used.append(f"A: {src_a['name']}")
    if src_b:
        sources_used.append(f"B: {src_b['name']}")
    exps = explain_run(state, run)["by_id"]

    if run.get("blocks"):
        warnings.extend(run["blocks"])
    if run.get("issues_a") or run.get("issues_b"):
        warnings.append(f"Veri kalitesi uyarısı: A'da {len(run['issues_a'])}, B'de {len(run['issues_b'])} sorunlu satır.")

    for row in run["results"]:
        exp = exps.get(row["id"], {})
        track = state["follow"].get(row["id"], {})
        status = track.get("status", STATUSES[0] if row["result"] not in (MATCH, SINGLE) else "Eşleşti")
        refs = []
        if row.get("rows_a"):
            refs.append(f"A satır {','.join(map(str, row['rows_a'][:5]))}")
        if row.get("rows_b"):
            refs.append(f"B satır {','.join(map(str, row['rows_b'][:5]))}")
        docs = sorted({d for h in exp.get("hypotheses", []) for d in h.get("documents", [])})
        records.append({
            "token": row["token"],
            "title": row["title"],
            "company": run["spec"]["company"],
            "document": ", ".join(docs[:3]),
            "date": row["period"],
            "a_amount": row["a"],
            "b_amount": row["b"],
            "delta": row["delta"] if row["delta"] is not None else 0,
            "currency": row["currency"],
            "status": status,
            "reason": exp.get("primary_label") or row["result"],
            "source_ref": " | ".join(refs) or "—",
            "is_opening": False,
            "result": row["result"],
            "unexplained_amount": exp.get("unexplained_amount", 0),
        })
    return records, sources_used, warnings, run["spec"]["company"]


def build_report(state, raw_spec, layout_path=None):
    """Deterministically apply RaporSpec to produce row funnel, detail, excluded, party summary, and verified totals."""
    spec = validate_spec(raw_spec)
    records, sources_used, warnings, inferred_company = _load_records_for_spec(state, spec)
    company = spec["company"] or inferred_company or "—"

    funnel = [{"step": "Yüklenen satırlar", "count": len(records)}]
    current = list(records)
    excluded_rows = []

    def apply_filter(label, predicate):
        nonlocal current
        kept = []
        for rec in current:
            if predicate(rec):
                kept.append(rec)
            else:
                excluded_rows.append({**rec, "excluded_reason": label})
        current = kept
        funnel.append({"step": label, "count": len(current)})

    # 1. Opening filter
    if spec["include_opening"] == "exclude":
        apply_filter("Devir kayıtları hariç", lambda r: not r.get("is_opening"))

    # 2. Company filter
    if spec["company"]:
        target_c = norm(spec["company"])
        apply_filter(f"Şirket: {spec['company']}", lambda r: not r["company"] or norm(r["company"]) == target_c)

    # 3. Period filter
    if spec["period_start"] or spec["period_end"]:
        ps = spec["period_start"] or "0000-01-01"
        pe = spec["period_end"] or "9999-12-31"
        apply_filter(f"Dönem: {ps} – {pe}", lambda r: bool(r["date"]) and ps <= r["date"] <= pe)

    # 4. Currency filter
    if spec["currency"]:
        apply_filter(f"Para birimi: {spec['currency']}", lambda r: r["currency"] == spec["currency"])

    # 5. Include / exclude parties
    if spec["include_parties"]:
        incs = [norm(x) for x in spec["include_parties"]]
        apply_filter(
            "Dahil cariler: " + ", ".join(spec["include_parties"]),
            lambda r: any(q in norm(f"{r['token']} {r['title']}") for q in incs),
        )
    if spec["exclude_parties"]:
        excs = [norm(x) for x in spec["exclude_parties"]]
        apply_filter(
            "Hariç cariler: " + ", ".join(spec["exclude_parties"]),
            lambda r: not any(q in norm(f"{r['token']} {r['title']}") for q in excs),
        )

    # 6. Document types
    if spec["doc_types"]:
        dts = [d.upper() for d in spec["doc_types"]]
        apply_filter(
            "Belge türü: " + ", ".join(dts),
            lambda r: any(dt in str(r["document"]).upper() for dt in dts),
        )

    # 7. Status filter
    if spec["statuses"]:
        sts = {norm(s) for s in spec["statuses"]}
        apply_filter("İşlem durumu filtresi", lambda r: norm(r["status"]) in sts)

    # 8. Amount threshold
    if spec["min_amount_kurus"] is not None:
        bound = spec["min_amount_kurus"]
        mode = spec["amount_mode"]
        apply_filter(
            f"Tutar ≥ {fmt_kurus(bound)}",
            lambda r: (abs(r["delta"]) if mode == "abs" else r["delta"]) >= bound,
        )
    if spec["max_amount_kurus"] is not None:
        bound = spec["max_amount_kurus"]
        mode = spec["amount_mode"]
        apply_filter(
            f"Tutar ≤ {fmt_kurus(bound)}",
            lambda r: (abs(r["delta"]) if mode == "abs" else r["delta"]) <= bound,
        )

    # Sorting (default: abs(delta) descending)
    rev = spec["sort_dir"] == "desc"
    key_fn = {
        "abs_delta": lambda r: abs(r["delta"] or 0),
        "delta": lambda r: r["delta"] or 0,
        "amount": lambda r: abs(r["a_amount"] or r["delta"] or 0),
        "date": lambda r: r["date"] or "",
        "title": lambda r: norm(r["title"]),
    }[spec["sort_by"]]
    current.sort(key=key_fn, reverse=rev)

    # Top N (excess goes to excluded_rows so detail + excluded == total_loaded!)
    if spec["top_n"] is not None and len(current) > spec["top_n"]:
        for rec in current[spec["top_n"] :]:
            excluded_rows.append({**rec, "excluded_reason": f"İlk {spec['top_n']} sınırı dışında"})
        current = current[: spec["top_n"]]
        funnel.append({"step": f"İlk {spec['top_n']} kayıt", "count": len(current)})

    # Aging buckets (if report_type == yaslandirma)
    today = date.today()
    aging_summary = []
    if spec["report_type"] == "yaslandirma":
        b_edges = spec["aging_buckets"]
        by_cur_bucket = defaultdict(lambda: defaultdict(int))
        for rec in current:
            try:
                age = max(0, (today - date.fromisoformat(rec["date"])).days)
            except ValueError:
                age = 0
            rec["age_days"] = age
            bucket_label = f"{b_edges[-1]}+ gün"
            prev = 0
            for edge in b_edges:
                if age <= edge:
                    bucket_label = f"{prev}–{edge} gün"
                    break
                prev = edge + 1
            rec["aging_bucket"] = bucket_label
            by_cur_bucket[rec["currency"]][bucket_label] += rec["delta"] or 0
        for cur, bmap in sorted(by_cur_bucket.items()):
            aging_summary.append({"currency": cur, "buckets": dict(bmap)})

    # Currency-separated totals (NEVER mix currencies!)
    totals_map = defaultdict(lambda: {"count": 0, "a_total": 0, "b_total": 0, "delta_total": 0, "delta_abs": 0})
    party_map = defaultdict(lambda: {"title": "", "count": 0, "a_total": 0, "b_total": 0, "delta_total": 0})

    for rec in current:
        c = rec["currency"]
        t = totals_map[c]
        t["count"] += 1
        t["a_total"] += rec["a_amount"] or 0
        t["b_total"] += rec["b_amount"] or 0
        t["delta_total"] += rec["delta"] or 0
        t["delta_abs"] += abs(rec["delta"] or 0)

        p = party_map[(rec["token"], c)]
        p["title"] = rec["title"]
        p["count"] += 1
        p["a_total"] += rec["a_amount"] or 0
        p["b_total"] += rec["b_amount"] or 0
        p["delta_total"] += rec["delta"] or 0

    totals = [{"currency": c, **v} for c, v in sorted(totals_map.items())]
    party_summary = [
        {"token": tok, "currency": cur, **v}
        for (tok, cur), v in sorted(party_map.items(), key=lambda kv: (-abs(kv[1]["delta_total"]), kv[0]))
    ]

    if len(totals) > 1:
        warnings.append("Çoklu para birimi tespit edildi: Para birimleri ayrı ayrı toplanmış, asla karıştırılmamıştır.")
    if spec["report_type"] in ("fark_listesi", "yaslandirma"):
        warnings.append(UNEXPLAINED_ADVISORY)

    # Control check: Detail sum == Summary sum per currency
    control_ok = all(
        sum(r["delta"] or 0 for r in current if r["currency"] == t["currency"]) == t["delta_total"]
        for t in totals
    )

    # Draft 1-3 sentence commentary using ONLY verified deterministic numbers
    cur_parts = [f"{t['currency']}: {t['count']} kayıt, net {fmt_kurus(t['delta_total'], t['currency'])}" for t in totals]
    draft_comment = (
        f"[Taslak] Yüklenen {len(records)} kayıttan uygulanan kısıtlar sonrası {len(current)} kayıt rapora dahil edildi "
        f"({len(excluded_rows)} kayıt elendi). "
        + ("Para birimi bazında toplamlar: " + "; ".join(cur_parts) + ". " if cur_parts else "Kısıtlara uyan kayıt bulunamadı. ")
        + "Kontrol satırı: Detay toplamı = Özet toplamı " + ("✓" if control_ok else "✗")
    )

    layout = load_layout(layout_path)
    _log_audit(state, "build_report", {"report_type": spec["report_type"], "kept": len(current), "excluded": len(excluded_rows)}, "Rapor oluşturuldu")

    return {
        "generated_at": now(),
        "title": spec["title"] or REPORT_TYPES[spec["report_type"]],
        "company": company,
        "period": f"{spec['period_start'] or 'Tümü'} – {spec['period_end'] or 'Tümü'}",
        "spec": spec,
        "human_constraints": describe_spec_turkish(spec),
        "sources_used": sources_used,
        "total_loaded": len(records),
        "row_funnel": funnel,
        "detail": current,
        "excluded": excluded_rows,
        "party_summary": party_summary,
        "totals": totals,
        "aging_summary": aging_summary,
        "control_check": control_ok,
        "draft_comment": draft_comment,
        "warnings": warnings,
        "layout": layout,
    }


def _safe_text(val):
    """Return string safe from formula execution (xlsxwriter write_string also disables formulas)."""
    s = str(val if val is not None else "")
    return s[:32767]


def build_report_xlsx(report_data, layout_path=None):
    """Export report_data to a working-paper style Excel workbook configurable via rapor_duzeni.json."""
    layout = load_layout(layout_path) if layout_path else (report_data.get("layout") or load_layout())
    sheets_cfg = layout["sheets"]
    cols_cfg = layout["detail_columns"]
    footer_txt = layout.get("footer", "Sayfa &P / &N")

    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        title_fmt = book.add_format({"bold": True, "font_size": 13, "font_color": "#143145"})
        sub_fmt = book.add_format({"italic": True, "bg_color": "#F1F5F9", "text_wrap": True, "valign": "vcenter", "border": 1})
        head_fmt = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF", "text_wrap": True, "valign": "vcenter"})
        num_fmt = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00)", "valign": "top"})
        dt_fmt = book.add_format({"num_format": "dd.mm.yyyy", "valign": "top"})
        txt_fmt = book.add_format({"text_wrap": True, "valign": "top"})
        ok_fmt = book.add_format({"bold": True, "font_color": "#166534", "bg_color": "#DCFCE7", "border": 1})
        box_fmt = book.add_format({"border": 1, "valign": "vcenter"})

        def prep_sheet(ws, header_row=0):
            ws.set_landscape()
            ws.fit_to_pages(1, 0)
            ws.set_footer(footer_txt)
            ws.freeze_panes(header_row + 1, 0)
            ws.repeat_rows(header_row, header_row)

        # 1. ÖZET
        ws_sum = book.add_worksheet(sheets_cfg["summary"][:31])
        ws_sum.set_landscape()
        ws_sum.fit_to_pages(1, 0)
        ws_sum.set_footer(footer_txt)
        ws_sum.set_column(0, 0, 26)
        ws_sum.set_column(1, 4, 22)

        ws_sum.write_string(0, 0, _safe_text(report_data["title"]), title_fmt)
        ws_sum.merge_range(1, 0, 1, 4, _safe_text(report_data["draft_comment"]), sub_fmt)
        ws_sum.set_row(1, 42)

        meta_rows = [
            ("Şirket", report_data["company"]),
            ("Dönem", report_data["period"]),
            ("Hazırlama tarihi", report_data["generated_at"]),
            ("Kaynak dosya(lar)", ", ".join(report_data["sources_used"]) or "—"),
            ("Yüklenen / Dahil / Elenen", f"{report_data['total_loaded']} / {len(report_data['detail'])} / {len(report_data['excluded'])}"),
        ]
        r = 3
        for k_lbl, v_lbl in meta_rows:
            ws_sum.write_string(r, 0, k_lbl, box_fmt)
            ws_sum.write_string(r, 1, _safe_text(v_lbl), box_fmt)
            r += 1

        # Signature block
        r += 1
        ws_sum.write_row(r, 0, ["Hazırlayan", "Kontrol eden", "Onay"], head_fmt)
        r += 1
        ws_sum.write_row(r, 0, ["", "", ""], box_fmt)
        ws_sum.set_row(r, 26)

        # Per-currency totals (NEVER mixed)
        r += 2
        ws_sum.write_row(r, 0, ["Para birimi", "Kayıt sayısı", "A toplamı", "B toplamı", "Net fark toplamı"], head_fmt)
        r += 1
        for t in report_data["totals"]:
            ws_sum.write_string(r, 0, _safe_text(t["currency"]), txt_fmt)
            ws_sum.write_number(r, 1, t["count"])
            ws_sum.write_number(r, 2, t["a_total"] / 100, num_fmt)
            ws_sum.write_number(r, 3, t["b_total"] / 100, num_fmt)
            ws_sum.write_number(r, 4, t["delta_total"] / 100, num_fmt)
            r += 1

        r += 1
        check_text = "Detay toplamı = Özet toplamı ✓" if report_data["control_check"] else "Detay toplamı ≠ Özet toplamı ✗"
        ws_sum.merge_range(r, 0, r, 4, check_text, ok_fmt)

        # 2. DETAY
        ws_det = book.add_worksheet(sheets_cfg["detail"][:31])
        ws_det.write_row(0, 0, [c["label"] for c in cols_cfg], head_fmt)
        ws_det.set_row(0, 26)
        prep_sheet(ws_det, 0)
        money_keys = {"a_amount", "b_amount", "delta"}
        for idx, c in enumerate(cols_cfg):
            ws_det.set_column(idx, idx, 28 if c["key"] in ("title", "reason", "source_ref") else 16)
        for r_idx, rec in enumerate(report_data["detail"], 1):
            for c_idx, c in enumerate(cols_cfg):
                k = c["key"]
                val = rec.get(k)
                if val is None or val == "":
                    continue
                if k in money_keys:
                    ws_det.write_number(r_idx, c_idx, val / 100, num_fmt)
                elif k == "date":
                    try:
                        ws_det.write_datetime(r_idx, c_idx, date.fromisoformat(str(val)), dt_fmt)
                    except ValueError:
                        ws_det.write_string(r_idx, c_idx, _safe_text(val), txt_fmt)
                else:
                    ws_det.write_string(r_idx, c_idx, _safe_text(val), txt_fmt)
        if report_data["detail"]:
            ws_det.autofilter(0, 0, len(report_data["detail"]), len(cols_cfg) - 1)

        # 3. CARİ ÖZET
        ws_par = book.add_worksheet(sheets_cfg["party_summary"][:31])
        ws_par.write_row(0, 0, ["Cari kodu", "Unvan", "Para birimi", "Kayıt sayısı", "A toplamı", "B toplamı", "Net fark"], head_fmt)
        prep_sheet(ws_par, 0)
        ws_par.set_column(0, 0, 16)
        ws_par.set_column(1, 1, 30)
        ws_par.set_column(2, 6, 16)
        for r_idx, p in enumerate(report_data["party_summary"], 1):
            ws_par.write_string(r_idx, 0, _safe_text(p["token"]), txt_fmt)
            ws_par.write_string(r_idx, 1, _safe_text(p["title"]), txt_fmt)
            ws_par.write_string(r_idx, 2, _safe_text(p["currency"]), txt_fmt)
            ws_par.write_number(r_idx, 3, p["count"])
            ws_par.write_number(r_idx, 4, p["a_total"] / 100, num_fmt)
            ws_par.write_number(r_idx, 5, p["b_total"] / 100, num_fmt)
            ws_par.write_number(r_idx, 6, p["delta_total"] / 100, num_fmt)
        if report_data["party_summary"]:
            ws_par.autofilter(0, 0, len(report_data["party_summary"]), 6)

        # 4. ELENEN SATIRLAR
        ws_exc = book.add_worksheet(sheets_cfg["excluded"][:31])
        ws_exc.write_row(0, 0, ["Cari kodu", "Unvan", "Belge no", "Tarih", "Tutar/Fark", "Para birimi", "Elenme nedeni", "Kaynak satır"], head_fmt)
        prep_sheet(ws_exc, 0)
        ws_exc.set_column(0, 0, 16)
        ws_exc.set_column(1, 1, 28)
        ws_exc.set_column(2, 5, 16)
        ws_exc.set_column(6, 7, 30)
        for r_idx, rec in enumerate(report_data["excluded"], 1):
            ws_exc.write_string(r_idx, 0, _safe_text(rec.get("token")), txt_fmt)
            ws_exc.write_string(r_idx, 1, _safe_text(rec.get("title")), txt_fmt)
            ws_exc.write_string(r_idx, 2, _safe_text(rec.get("document")), txt_fmt)
            ws_exc.write_string(r_idx, 3, _safe_text(rec.get("date")), txt_fmt)
            ws_exc.write_number(r_idx, 4, (rec.get("delta") or 0) / 100, num_fmt)
            ws_exc.write_string(r_idx, 5, _safe_text(rec.get("currency")), txt_fmt)
            ws_exc.write_string(r_idx, 6, _safe_text(rec.get("excluded_reason")), txt_fmt)
            ws_exc.write_string(r_idx, 7, _safe_text(rec.get("source_ref")), txt_fmt)
        if report_data["excluded"]:
            ws_exc.autofilter(0, 0, len(report_data["excluded"]), 7)

        # 5. KISITLAR VE VARSAYIMLAR
        ws_con = book.add_worksheet(sheets_cfg["constraints"][:31])
        ws_con.write_row(0, 0, ["Uygulanan Kısıt / Adım", "Değer"], head_fmt)
        prep_sheet(ws_con, 0)
        ws_con.set_column(0, 0, 34)
        ws_con.set_column(1, 1, 56)
        r_idx = 1
        ws_con.write_string(r_idx, 0, "Kaynak dosyalar", txt_fmt)
        ws_con.write_string(r_idx, 1, _safe_text(", ".join(report_data["sources_used"])), txt_fmt)
        r_idx += 1
        for line in report_data["human_constraints"]:
            k_part, _, v_part = line.partition(":")
            ws_con.write_string(r_idx, 0, _safe_text(k_part), txt_fmt)
            ws_con.write_string(r_idx, 1, _safe_text(v_part.strip()), txt_fmt)
            r_idx += 1
        r_idx += 1
        ws_con.write_row(r_idx, 0, ["Satır Hunisi Adımı", "Kalan Satır"], head_fmt)
        r_idx += 1
        for step in report_data["row_funnel"]:
            ws_con.write_string(r_idx, 0, _safe_text(step["step"]), txt_fmt)
            ws_con.write_number(r_idx, 1, step["count"])
            r_idx += 1

        # 6. UYARILAR
        ws_war = book.add_worksheet(sheets_cfg["warnings"][:31])
        ws_war.write_row(0, 0, ["Uyarı"], head_fmt)
        prep_sheet(ws_war, 0)
        ws_war.set_column(0, 0, 90)
        if report_data["warnings"]:
            for r_idx, w in enumerate(report_data["warnings"], 1):
                ws_war.write_string(r_idx, 0, _safe_text(w), txt_fmt)
        else:
            ws_war.write_string(1, 0, "Özel veri kalitesi veya kapsam uyarısı bulunmadı.", txt_fmt)

    return buf.getvalue()


def save_recipe(state, name, raw_spec):
    spec = validate_spec(raw_spec)
    name = str(name or "").strip()
    if not name:
        raise ValueError("Rapor tarifi adı girin.")
    recipes = state.setdefault("report_recipes", {})
    rid = key([norm(name)])
    recipes[rid] = {"id": rid, "name": name, "spec": spec, "at": now()}
    _log_audit(state, "save_recipe", {"name": name}, f"Rapor tarifi kaydedildi: {name}")
    return recipes[rid]
