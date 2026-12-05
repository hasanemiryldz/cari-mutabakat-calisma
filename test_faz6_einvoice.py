"""Faz 6 tests: UBL-TR XML parsing, XXE/DOCTYPE rejection, >5MB rejection, dedup, company check, PDF text."""

from __future__ import annotations

from pathlib import Path
import unittest

from einvoice import extract_pdf_text_suggestions, import_einvoice, parse_ubl_tr_xml

EXAMPLES = Path(__file__).resolve().parent / "examples"

VALID_UBL = b"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>ABC2026000000123</cbc:ID>
  <cbc:IssueDate>2026-10-15</cbc:IssueDate>
  <cbc:InvoiceTypeCode>SATIS</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>TRY</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty>
    <cac:Party><cac:PartyIdentification><cbc:ID schemeID="VKN">1234567890</cbc:ID></cac:PartyIdentification></cac:Party>
  </cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty>
    <cac:Party><cac:PartyIdentification><cbc:ID schemeID="VKN">9900000001</cbc:ID></cac:PartyIdentification></cac:Party>
  </cac:AccountingCustomerParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="TRY">200.00</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:TaxExclusiveAmount currencyID="TRY">1000.00</cbc:TaxExclusiveAmount>
    <cbc:PayableAmount currencyID="TRY">1200.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
</Invoice>"""


class Faz6EinvoiceTests(unittest.TestCase):
    def test_valid_ubl_tr_exact_kurus_and_row_linking(self) -> None:
        parsed = parse_ubl_tr_xml(VALID_UBL)
        self.assertEqual(parsed["invoice_id"], "ABC2026000000123")
        self.assertEqual(parsed["tax_exclusive_kurus"], 100000)
        self.assertEqual(parsed["tax_amount_kurus"], 20000)
        self.assertEqual(parsed["payable_kurus"], 120000)

        state: dict = {
            "sources": {
                "s1": {
                    "spec": {"date_field": "date"},
                    "rows": [{"number": 4, "values": {"document": "ABC2026000000123", "tax_id": "1234567890", "date": "2026-10-15"}}],
                }
            }
        }
        rec = import_einvoice(state, VALID_UBL, company_vkn="9900000001")
        self.assertEqual(rec["link_status"], "bağlandı")
        self.assertEqual(rec["linked_rows"], [{"source_id": "s1", "row_number": 4}])

        # Duplicate rejected
        with self.assertRaises(ValueError):
            import_einvoice(state, VALID_UBL, company_vkn="9900000001")

    def test_negative_xml_cases_leave_no_records(self) -> None:
        state: dict = {}
        # DOCTYPE / ENTITY rejected
        xxe = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bar">]><Invoice/>'
        with self.assertRaises(ValueError):
            import_einvoice(state, xxe)
        # Malformed XML rejected
        with self.assertRaises(ValueError):
            import_einvoice(state, b"<Invoice><broken>")
        # Missing fields rejected
        with self.assertRaises(ValueError):
            import_einvoice(state, b"<Invoice><ID>1</ID></Invoice>")
        # > 5 MB rejected
        with self.assertRaises(ValueError):
            import_einvoice(state, b" " * (5 * 1024 * 1024 + 10))
        # Different company VKN rejected
        with self.assertRaises(ValueError):
            import_einvoice(state, VALID_UBL, company_vkn="5555555555")
        self.assertEqual(len(state.get("einvoices", {})), 0)

    def test_pdf_text_layer_suggestion_without_ocr(self) -> None:
        pdf_bytes = (EXAMPLES / "ORNEK-Mahsup-Belgesi.pdf").read_bytes()
        sugg = extract_pdf_text_suggestions(pdf_bytes)
        self.assertTrue(sugg["requires_confirmation"])
        self.assertFalse(sugg["ocr_used"])
        self.assertIsInstance(sugg["suggested_type"], str)


if __name__ == "__main__":
    unittest.main()
