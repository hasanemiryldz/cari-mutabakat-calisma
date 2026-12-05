"""Deterministic parsing utilities: Turkish normalization, ISO dates, integer kurus, CSV/XLSX reading."""

from __future__ import annotations

import csv
import hashlib
import io
from itertools import islice
import math
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from zipfile import ZipFile

from openpyxl import load_workbook

MAX_ROWS = 50001
MAX_COLS = 150
MAX_KURUS = 999_999_999_999
MAX_XLSX_UNCOMPRESSED = 64 * 1024 * 1024
SUPPORTED_CURRENCIES = {"TRY", "USD", "EUR"}
EXCEL_FORMULA_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}
CURRENCY_TOKENS = ("TRY", "TL", "₺", "USD", "$", "EUR", "€")


def normalized(value: Any) -> str:
    """Normalize Turkish text for case-insensitive matching."""
    return " ".join(str(value or "").strip().replace("İ", "i").replace("I", "ı").lower().split())


def normalize_currency(value: Any) -> str:
    """Normalize and validate currency code against supported currencies (TRY, USD, EUR)."""
    code = str(value or "").strip().upper()
    code = {"TL": "TRY", "₺": "TRY", "$": "USD", "€": "EUR"}.get(code, code)
    if not code:
        raise ValueError("Para birimi eksik; kullanıcı onayı olmadan varsayılamaz.")
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Desteklenmeyen para birimi ({code}). Desteklenenler: TRY, USD, EUR.")
    return code


def day(value: Any, *, date_format: str = "auto") -> str:
    """Parse date/datetime or explicit string date into ISO YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()[:10]
    text = str(value or "").strip()
    if not text:
        raise ValueError("Tarih boş.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", text):
        return datetime.strptime(text, "%d.%m.%Y").date().isoformat()
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
        p1, p2, yr = (int(x) for x in text.split("/"))
        if date_format == "mdy":
            return date(yr, p1, p2).isoformat()
        if date_format == "dmy":
            return date(yr, p2, p1).isoformat()
        if p1 <= 12 and p2 <= 12 and p1 != p2:
            raise ValueError(f"Belirsiz tarih biçimi ({text}): GG/AA/YYYY mi AA/GG/YYYY mi olduğunu seçin.")
        if p1 > 12:
            return date(yr, p2, p1).isoformat()
        return date(yr, p1, p2).isoformat()
    raise ValueError("Tarih GG.AA.YYYY veya YYYY-AA-GG olmalı.")


def _strip_currency_affixes(text: str) -> str:
    out = text.strip()
    for tok in CURRENCY_TOKENS:
        if out.upper().endswith(tok):
            out = out[:-len(tok)].strip()
        if out.upper().startswith(tok):
            out = out[len(tok):].strip()
    return out


def money(
    value: Any,
    *,
    number_format: str = "auto",
    allow_rounding: bool = False,
) -> int:
    """Parse monetary value into exact integer kurus/cent using Decimal; reject ambiguous or >2 decimal inputs."""
    if isinstance(value, bool) or value is None:
        raise ValueError("Tutar biçimi geçersiz.")
    if isinstance(value, int):
        cents = Decimal(value) * 100
        if abs(cents) > MAX_KURUS:
            raise ValueError("Tutar desteklenen sınırda olmalı.")
        return int(cents)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Tutar biçimi geçersiz.")
        if abs(value - round(value, 2)) <= 1e-6:
            dec = Decimal(f"{round(value, 2):.2f}")
        else:
            dec = Decimal(str(value))
            if not allow_rounding:
                raise ValueError("Tutar ikiden fazla anlamlı ondalık içeriyor; yuvarlama onayı gerekir.")
        cents = (dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP) if allow_rounding else dec * 100
        if abs(cents) > MAX_KURUS:
            raise ValueError("Tutar desteklenen sınırda olmalı.")
        return int(cents)

    raw = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not raw:
        raise ValueError("Tutar boş.")
    negative = False
    if raw.startswith("(") and raw.endswith(")"):
        negative = True
        raw = raw[1:-1].strip()
    raw = _strip_currency_affixes(raw)
    if raw.endswith("-") and not raw.startswith("-"):
        negative = True
        raw = raw[:-1].strip()
    elif raw.startswith("-"):
        negative = not negative
        raw = raw[1:].strip()
    elif raw.startswith("+"):
        raw = raw[1:].strip()
    raw = _strip_currency_affixes(raw)
    if not raw:
        raise ValueError("Tutar biçimi geçersiz.")

    has_dot = "." in raw
    has_comma = "," in raw
    normalized_num = raw

    if has_dot and has_comma:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d+", raw):
            normalized_num = raw.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d+", raw):
            normalized_num = raw.replace(",", "")
        else:
            raise ValueError("Tutar biçimi geçersiz.")
    elif has_comma:
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw):
            if number_format == "en":
                normalized_num = raw.replace(",", "")
            elif number_format == "tr":
                normalized_num = raw.replace(",", ".")
            else:
                raise ValueError(f"Belirsiz sayı biçimi ({value}): binlik ayraç mı ondalık mı olduğunu dosya biçiminde onaylayın.")
        elif re.fullmatch(r"\d+,\d+", raw):
            normalized_num = raw.replace(",", ".")
        else:
            raise ValueError("Tutar biçimi geçersiz.")
    elif has_dot:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
            if number_format == "tr":
                normalized_num = raw.replace(".", "")
            elif number_format == "en":
                normalized_num = raw
            else:
                raise ValueError(f"Belirsiz sayı biçimi ({value}): binlik ayraç mı ondalık mı olduğunu dosya biçiminde onaylayın.")
        elif re.fullmatch(r"\d+\.\d+", raw):
            normalized_num = raw
        else:
            raise ValueError("Tutar biçimi geçersiz.")
    elif not re.fullmatch(r"\d+", raw):
        raise ValueError("Tutar biçimi geçersiz.")

    try:
        dec = Decimal(normalized_num)
        if negative:
            dec = -dec
        scaled = dec * 100
        if not scaled.is_finite():
            raise ValueError("Tutar biçimi geçersiz.")
        if scaled != scaled.to_integral_value():
            if not allow_rounding:
                raise ValueError("Tutar ikiden fazla anlamlı ondalık içeriyor; yuvarlama onayı gerekir.")
            scaled = scaled.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        if abs(scaled) > MAX_KURUS:
            raise ValueError("Tutar desteklenen sınırda olmalı.")
        return int(scaled)
    except InvalidOperation as exc:
        raise ValueError("Tutar biçimi geçersiz.") from exc


def detect_csv_meta(raw: bytes, heading: int = 1) -> tuple[str, str, str]:
    """Decode CSV with UTF-8-SIG or CP1254 and detect delimiter."""
    encoding = "utf-8-sig"
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding = "cp1254"
        content = raw.decode("cp1254")
    if not 1 <= heading <= MAX_ROWS:
        raise ValueError("Başlık satırını doğru seçin.")

    def header_width(sep: str) -> int:
        reader = csv.reader(io.StringIO(content, newline=""), delimiter=sep)
        chosen = next(islice(reader, heading - 1, heading), [])
        return sum(bool(v.strip()) for v in chosen)

    delimiter = max((";", ",", "\t"), key=header_width)
    return content, encoding, delimiter


def _read_csv_rows(
    raw: bytes,
    heading: int,
    *,
    delimiter: str | None = None,
) -> tuple[list[str], str, list[tuple[int, list[Any], Any]], dict[str, Any]]:
    content, encoding, detected_delim = detect_csv_meta(raw, heading)
    sep = delimiter or detected_delim
    reader = csv.reader(io.StringIO(content, newline=""), delimiter=sep, strict=True)
    rows: list[tuple[int, list[Any], Any]] = []
    while True:
        line = reader.line_num + 1
        try:
            cells = next(reader)
        except StopIteration:
            break
        if len(rows) >= MAX_ROWS or len(cells) > MAX_COLS:
            raise ValueError("En fazla 50.000 veri satırı ve 150 sütun desteklenir.")
        rows.append((line, cells, set()))
    return ["CSV"], "CSV", rows, {"encoding": encoding, "delimiter": sep}


def _check_xlsx_zip_limits(raw: bytes) -> None:
    with ZipFile(io.BytesIO(raw), "r") as zf:
        total = sum(info.file_size for info in zf.infolist())
        if total > MAX_XLSX_UNCOMPRESSED:
            raise ValueError("XLSX dosyası açıldığında izin verilen boyut sınırını (64 MB) aşıyor.")


def _read_xlsx_rows(
    raw: bytes,
    sheet: str | None,
) -> tuple[list[str], str, list[tuple[int, list[Any], Any]], dict[str, Any]]:
    _check_xlsx_zip_limits(raw)
    book_f = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    book_v = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        pages = book_f.sheetnames
        chosen = sheet or pages[0]
        if chosen not in pages:
            raise ValueError("Çalışma sayfası bulunamadı.")
        ws_f = book_f[chosen]
        ws_v = book_v[chosen]
        if (ws_f.max_row or 0) > MAX_ROWS or (ws_f.max_column or 0) > MAX_COLS:
            raise ValueError("En fazla 50.000 veri satırı ve 150 sütun desteklenir.")
        rows: list[tuple[int, list[Any], Any]] = []
        for number, (cells_f, cells_v) in enumerate(zip(ws_f.iter_rows(), ws_v.iter_rows()), 1):
            values: list[Any] = []
            formula_missing: set[int] = set()
            for col_idx, (cf, cv) in enumerate(zip(cells_f, cells_v)):
                is_formula = cf.data_type == "f" or (isinstance(cf.value, str) and cf.value.startswith("="))
                val = cv.value if is_formula else cf.value
                if is_formula and (val is None or str(val).strip() in EXCEL_FORMULA_ERRORS):
                    formula_missing.add(col_idx)
                if isinstance(val, int) and re.fullmatch("0{2,}", cf.number_format or ""):
                    val = str(val).zfill(len(cf.number_format))
                values.append(val)
            rows.append((number, values, formula_missing))
        meta = {"encoding": "xlsx", "delimiter": "", "epoch": str(book_f.epoch)[:10]}
        return pages, chosen, rows, meta
    finally:
        book_f.close()
        book_v.close()


def read_file_detailed(
    name: str,
    raw: bytes,
    sheet: str | None = None,
    heading: int = 1,
    *,
    delimiter: str | None = None,
) -> tuple[list[str], str, list[str], list[tuple[int, list[Any], set[int]]], dict[str, Any]]:
    """Read CSV or XLSX bytes into (pages, sheet, header, data_rows_with_missing_formula_cols, meta)."""
    low = name.lower()
    if low.endswith(".csv"):
        pages, chosen, rows, meta = _read_csv_rows(raw, heading, delimiter=delimiter)
    elif low.endswith(".xlsx"):
        pages, chosen, rows, meta = _read_xlsx_rows(raw, sheet)
    else:
        raise ValueError("CSV veya .xlsx seçin.")
    if len(rows) > MAX_ROWS or any(len(vals) > MAX_COLS for _, vals, _ in rows):
        raise ValueError("En fazla 50.000 veri satırı ve 150 sütun desteklenir.")
    if not 1 <= heading <= len(rows) or not any(rows[heading - 1][1]):
        raise ValueError("Başlık satırını doğru seçin.")
    width = max(len(vals) for _, vals, _ in rows)
    header = [str(x or "").strip() or f"Sütun {i + 1}" for i, x in enumerate(rows[heading - 1][1])]
    header += [f"Sütun {i + 1}" for i in range(len(header), width)]
    return pages, chosen, header, rows[heading:], meta


def read_file(
    name: str,
    raw: bytes,
    sheet: str | None = None,
    heading: int = 1,
) -> tuple[list[str], str, list[str], list[tuple[int, list[Any], set[int]]]]:
    """Backwards-compatible wrapper returning (pages, sheet, header, data_rows)."""
    pages, chosen, header, rows, _ = read_file_detailed(name, raw, sheet, heading)
    return pages, chosen, header, rows


def fingerprint(raw: bytes) -> str:
    """Return SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(raw).hexdigest()


def safe_excel_text(value: Any) -> str:
    """Prevent Excel formula injection for text cells starting with =, +, -, @."""
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@"):
        return "'" + text
    return text
