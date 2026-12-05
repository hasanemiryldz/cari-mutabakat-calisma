"""Deterministic dirty money/date cleaners, canonical Turkish titles, and VKN/TCKN checksums."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import math
import re
from typing import Any

from core.parsing import MAX_KURUS, normalized

DEFAULT_SYNONYMS: dict[str, list[str]] = {
    "title": ["unvan", "cari unvan", "cari adı", "firma adı", "müşteri adı", "hesap adı"],
    "account": ["cari kod", "cari kodu", "hesap kodu", "muhasebe kodu"],
    "tax_id": ["vergi numarası", "vergi no", "vkn", "tckn", "vkn/tckn"],
    "company": ["şirket", "firma", "kurum"],
    "date": ["kayıt tarihi", "işlem tarihi", "fiş tarihi", "tarih"],
    "doc_date": ["belge tarihi", "fatura tarihi", "evrak tarihi"],
    "voucher": ["fiş numarası", "fiş no", "yevmiye no"],
    "document": ["belge numarası", "belge no", "fatura no", "evrak no"],
    "debit": ["borç", "borç tutarı"],
    "credit": ["alacak", "alacak tutarı"],
    "balance": ["bakiye", "son bakiye"],
    "amount": ["işlem tutarı", "tutar", "net tutar"],
    "currency": ["para birimi", "döviz", "pb"],
    "status": ["işlem durumu", "durum"],
    "description": ["açıklama", "izahat"],
    "opening": ["devir kaydı", "devir", "açılış"],
}


def _strip_currency_affix(text: str) -> tuple[str, bool]:
    cleaned = re.sub(r"^(?:₺|TL|TRY)\s*", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*(?:₺|TL|TRY)$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip(), cleaned.strip() != text.strip()


def _parse_sign(text: str) -> tuple[str, int, str]:
    if text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip(), -1, "parantez_negatif"
    if text.endswith("-") and not text.startswith("-"):
        return text[:-1].strip(), -1, "sonda_eksi"
    if text.startswith("-"):
        return text[1:].strip(), -1, ""
    if text.startswith("+"):
        return text[1:].strip(), 1, ""
    return text, 1, ""


def _resolve_separators(body: str, profile: str | None) -> str:
    has_dot, has_comma = "." in body, "," in body
    if has_dot and has_comma:
        dec = "," if body.rfind(",") > body.rfind(".") else "."
        thou = "." if dec == "," else ","
        parts = body.split(dec)
        if len(parts) != 2 or not parts[1].isdigit() or len(parts[1]) > 2:
            raise ValueError("Tutar ondalık biçimi geçersiz.")
        return parts[0].replace(thou, "") + "." + parts[1]
    sep = "," if has_comma else ("." if has_dot else "")
    if not sep:
        return body
    parts = body.split(sep)
    if len(parts) > 2:
        if all(p.isdigit() for p in parts) and all(len(p) == 3 for p in parts[1:]):
            return "".join(parts)
        raise ValueError("Tutar binlik ayracı geçersiz.")
    whole, frac = parts
    if len(frac) == 3 and whole.isdigit() and frac.isdigit():
        if profile == "tr" and sep == ".":
            return whole + frac
        if profile == "en" and sep == ",":
            return whole + frac
        raise ValueError("Belirsiz binlik/ondalık ayracı (sütun profili tr/en gerekli).")
    if not (whole.isdigit() and frac.isdigit() and 1 <= len(frac) <= 2):
        raise ValueError("Tutar biçimi geçersiz.")
    return whole + "." + frac


def parse_dirty_money(value: Any, profile: str | None = None) -> tuple[int, list[str]]:
    """Parse dirty monetary value to integer kurus and list of applied cleanup tags."""
    tags: list[str] = []
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Tutar sonlu sayı olmalı.")
        rounded = round(value, 2)
        if abs(value - rounded) > max(1e-6, abs(value) * 1e-6):
            raise ValueError("Tutar en fazla iki ondalık basamak içermeli.")
        return int(round(rounded * 100)), ["float_yuvarlandi"] if value != rounded else []
    raw = str(value or "").strip().replace("\u00a0", "").replace(" ", "")
    if not raw:
        raise ValueError("Tutar boş.")
    raw, had_cur = _strip_currency_affix(raw)
    if had_cur:
        tags.append("para_birimi_eki")
    body, sign, sign_tag = _parse_sign(raw)
    if sign_tag:
        tags.append(sign_tag)
    normalized_num = _resolve_separators(body, profile)
    try:
        cents = Decimal(normalized_num) * 100 * sign
    except InvalidOperation as exc:
        raise ValueError("Tutar biçimi geçersiz.") from exc
    if not cents.is_finite() or cents != cents.to_integral_value() or abs(cents) > MAX_KURUS:
        raise ValueError("Tutar desteklenen sınır dışında.")
    return int(cents), tags


def parse_dirty_date(value: Any, allow_two_digit_year: bool = False) -> tuple[str, list[str]]:
    """Parse dirty date formats (GG-AA-YYYY, YYYYAAGG, datetime with time) into ISO date."""
    if isinstance(value, datetime):
        return value.date().isoformat(), ["saat_atildi"]
    if isinstance(value, date):
        return value.isoformat()[:10], []
    text = str(value or "").strip()
    if not text:
        raise ValueError("Tarih boş.")
    tags: list[str] = []
    if " " in text or "T" in text:
        text = re.split(r"[ T]", text, maxsplit=1)[0]
        tags.append("saat_atildi")
    if re.fullmatch(r"\d{8}", text):
        return datetime.strptime(text, "%Y%m%d").date().isoformat(), tags + ["yyyyaagg"]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            iso = datetime.strptime(text, fmt).date().isoformat()
            if fmt == "%d-%m-%Y":
                tags.append("tireli_tarih")
            return iso, tags
        except ValueError:
            continue
    if allow_two_digit_year:
        for fmt in ("%d.%m.%y", "%d-%m-%y", "%d/%m/%y"):
            try:
                return datetime.strptime(text, fmt).date().isoformat(), tags + ["iki_haneli_yil"]
            except ValueError:
                continue
    raise ValueError("Tarih biçimi geçersiz veya iki haneli yıl profili açık değil.")


def canonical_title(title: str) -> str:
    """Return canonical Turkish company title without modifying the original string."""
    txt = normalized(title)
    txt = re.sub(r"[^\w\sçğıöşü]", " ", txt)
    txt = re.sub(r"\banonim\s+şirketi\b|\ba\s+ş\b|\baş\b", " aş ", txt)
    txt = re.sub(r"\blimited\s+şirketi\b|\bltd\s+şti\b|\bltd\b", " ltd ", txt)
    return " ".join(txt.split())


def validate_vkn(vkn: str) -> bool:
    """Verify official 10-digit Turkish VKN checksum."""
    digits = re.sub(r"\D", "", str(vkn or ""))
    if len(digits) != 10:
        return False
    nums = [int(c) for c in digits]
    total = 0
    for idx in range(9):
        tmp = (nums[idx] + (9 - idx)) % 10
        val = (tmp * (2 ** (9 - idx))) % 9
        total += 9 if (tmp != 0 and val == 0) else val
    return ((10 - (total % 10)) % 10) == nums[9]


def validate_tckn(tckn: str) -> bool:
    """Verify official 11-digit Turkish TCKN checksum."""
    digits = re.sub(r"\D", "", str(tckn or ""))
    if len(digits) != 11 or digits[0] == "0":
        return False
    d = [int(c) for c in digits]
    c10 = ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10
    c11 = sum(d[:10]) % 10
    return d[9] == c10 and d[10] == c11


def suggest_columns(header: list[str], synonyms: dict[str, list[str]] | None = None) -> dict[str, int]:
    """Suggest column mapping from editable synonym dictionary (user approval required)."""
    table = synonyms or DEFAULT_SYNONYMS
    norm_h = [normalized(h) for h in header]
    used: set[int] = set()
    suggested: dict[str, int] = {}
    for field, aliases in table.items():
        idx = next((i for i, h in enumerate(norm_h) if i not in used and any(h == a or a in h for a in aliases)), -1)
        if idx >= 0:
            suggested[field] = idx
            used.add(idx)
    return suggested
