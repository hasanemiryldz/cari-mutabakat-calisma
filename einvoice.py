"""Faz 6: Namespace-independent UBL-TR e-Invoice XML parser (XXE-safe) and pypdfium2 text-layer suggestions."""

from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree as ET

import pypdfium2 as pdfium

from core.db import key, now
from core.parsing import day, fingerprint, money, normalized

MAX_XML_BYTES = 5 * 1024 * 1024


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_child_text(node: ET.Element | None, *path: str) -> str:
    cur = node
    for step in path:
        if cur is None:
            return ""
        cur = next((ch for ch in cur if _local(ch.tag) == step), None)
    return (cur.text or "").strip() if cur is not None else ""


def _find_party_vkn(root: ET.Element, party_wrapper: str) -> str:
    wrap = next((ch for ch in root if _local(ch.tag) == party_wrapper), None)
    if wrap is None:
        return ""
    for elem in wrap.iter():
        if _local(elem.tag) == "PartyIdentification":
            ident = _find_child_text(elem, "ID")
            digits = re.sub(r"\D", "", ident)
            if len(digits) in (10, 11):
                return digits
    return ""


def parse_ubl_tr_xml(raw_bytes: bytes) -> dict[str, Any]:
    """Parse UBL-TR XML namespace-independently; reject >5 MB or DOCTYPE/ENTITY before parsing."""
    if not raw_bytes or len(raw_bytes) > MAX_XML_BYTES:
        raise ValueError("XML dosyası boş veya 5 MB sınırını aşıyor.")
    head_text = raw_bytes.decode("utf-8", errors="replace")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", head_text, re.IGNORECASE):
        raise ValueError("Güvenlik: DOCTYPE veya ENTITY içeren XML reddedildi.")
    try:
        root = ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise ValueError("Bozuk XML biçimi.") from exc

    inv_id = _find_child_text(root, "ID")
    issue_raw = _find_child_text(root, "IssueDate")
    inv_type = _find_child_text(root, "InvoiceTypeCode") or "SATIS"
    currency = (_find_child_text(root, "DocumentCurrencyCode") or "").upper()
    supplier_vkn = _find_party_vkn(root, "AccountingSupplierParty")
    customer_vkn = _find_party_vkn(root, "AccountingCustomerParty")
    excl_raw = _find_child_text(root, "LegalMonetaryTotal", "TaxExclusiveAmount")
    tax_raw = _find_child_text(root, "TaxTotal", "TaxAmount")
    payable_raw = _find_child_text(root, "LegalMonetaryTotal", "PayableAmount")

    missing = [
        name for name, val in (
            ("ID", inv_id), ("IssueDate", issue_raw), ("DocumentCurrencyCode", currency),
            ("SupplierVKN", supplier_vkn), ("CustomerVKN", customer_vkn), ("PayableAmount", payable_raw),
        ) if not val
    ]
    if missing:
        raise ValueError("Eksik UBL-TR alanları: " + ", ".join(missing))

    return {
        "sha256": fingerprint(raw_bytes),
        "invoice_id": inv_id,
        "issue_date": day(issue_raw),
        "invoice_type": inv_type,
        "currency": {"TL": "TRY", "₺": "TRY"}.get(currency, currency),
        "supplier_vkn": supplier_vkn,
        "customer_vkn": customer_vkn,
        "tax_exclusive_kurus": money(excl_raw) if excl_raw else 0,
        "tax_amount_kurus": money(tax_raw) if tax_raw else 0,
        "payable_kurus": money(payable_raw),
    }


def _match_source_rows(state: dict[str, Any], inv: dict[str, Any]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    target_doc = re.sub(r"[^a-z0-9]", "", normalized(inv["invoice_id"]))
    vkns = {inv["supplier_vkn"], inv["customer_vkn"]}
    for sid, src in (state.get("sources") or {}).items():
        df = src["spec"]["date_field"]
        for row in src.get("rows") or []:
            v = row["values"]
            row_doc = re.sub(r"[^a-z0-9]", "", normalized(v.get("document") or v.get("voucher") or ""))
            row_vkn = re.sub(r"\D", "", str(v.get("tax_id") or ""))
            if row_doc and row_doc == target_doc and (not row_vkn or row_vkn in vkns) and v.get(df) == inv["issue_date"]:
                hits.append({"source_id": sid, "row_number": row["number"]})
    return hits


def import_einvoice(
    state: dict[str, Any],
    raw_bytes: bytes,
    *,
    company_vkn: str | None = None,
) -> dict[str, Any]:
    """Validate, deduplicate, company-scope-check, link to rows, and store e-Invoice."""
    inv = parse_ubl_tr_xml(raw_bytes)
    if company_vkn:
        clean_cvkn = re.sub(r"\D", "", company_vkn)
        if clean_cvkn not in {inv["supplier_vkn"], inv["customer_vkn"]}:
            raise ValueError("Farklı şirkete ait e-Fatura reddedildi.")

    store = state.setdefault("einvoices", {})
    for existing in store.values():
        if existing["sha256"] == inv["sha256"] or (
            existing["invoice_id"] == inv["invoice_id"] and existing["supplier_vkn"] == inv["supplier_vkn"]
        ):
            raise ValueError("Aynı e-Fatura iki kez yüklenemez.")

    linked = _match_source_rows(state, inv)
    eid = key([inv["invoice_id"], inv["supplier_vkn"], inv["sha256"]])
    record = {
        "id": eid,
        "at": now(),
        **inv,
        "linked_rows": linked,
        "link_status": "bağlandı" if linked else "bağlanamadı",
    }
    store[eid] = record
    return record


def extract_pdf_text_suggestions(raw_pdf_bytes: bytes) -> dict[str, Any]:
    """Extract document type, number, and date suggestions from PDF text layer via pypdfium2 (NO OCR)."""
    doc = pdfium.PdfDocument(raw_pdf_bytes)
    try:
        chunks = []
        for idx in range(min(len(doc), 5)):
            page = doc[idx]
            textpage = page.get_textpage()
            chunks.append(textpage.get_text_range())
            textpage.close()
            page.close()
    finally:
        doc.close()

    full_text = "\n".join(chunks)
    low = normalized(full_text)
    doc_type = (
        "KDV-2 Beyannamesi" if "kdv-2" in low or "kdv 2" in low
        else "Mahsup Belgesi" if "mahsup" in low
        else "İade Belgesi" if "iade" in low
        else "Fatura" if "fatura" in low
        else "Diğer Belge"
    )
    doc_m = re.search(r"\b([A-ZÇĞİÖŞÜ]{2,5}[-/]\d{4}[-/]\d{2,10}|[A-Z]{3}20\d{2}\d{6,9})\b", full_text)
    date_m = re.search(r"\b(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\b", full_text)
    return {
        "requires_confirmation": True,
        "ocr_used": False,
        "suggested_type": doc_type,
        "suggested_number": doc_m.group(1) if doc_m else "",
        "suggested_date": day(date_m.group(1)) if date_m else "",
        "text_length": len(full_text.strip()),
    }
