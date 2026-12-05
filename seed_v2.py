"""Faz D: Deterministic anonymous demo dataset generator (D01-D31, 30 UBL-TR XMLs, 3 periods, scenario matrix)."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import random
from typing import Any
import xlsxwriter

from core.db import transaction
from core.parsing import fingerprint
from intake.cleaners import validate_vkn

COMPANY = "Demo Holding A.Ş. (KURGUSAL)"
VKN_WARNING = "Tüm VKN/TCKN numaraları KURGUSAL olarak üretilmiştir; rastlantıyla gerçek bir mükellefle çakışabilir."
HEADER = ["Unvan", "Cari kod", "Vergi numarası", "Şirket", "Kayıt tarihi", "Belge numarası", "Borç", "Alacak", "Para birimi", "İşlem durumu", "Devir kaydı", "Açıklama"]


def _tl(kurus: int) -> str:
    sign = "-" if kurus < 0 else ""
    k = abs(kurus)
    return sign + f"{k // 100:,}".replace(",", ".") + f",{k % 100:02d}"


def _gen_valid_vkn(rnd: random.Random) -> str:
    while True:
        cand = str(rnd.randint(1000000000, 9999999999))
        if validate_vkn(cand):
            return cand


def _make_ubl_xml(inv: dict[str, Any], customer_vkn: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" '
        'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
        'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">\n'
        f"  <cbc:ID>{inv['invoice_id']}</cbc:ID>\n"
        f"  <cbc:IssueDate>{inv['issue_date']}</cbc:IssueDate>\n"
        f"  <cbc:InvoiceTypeCode>{inv['invoice_type']}</cbc:InvoiceTypeCode>\n"
        f"  <cbc:DocumentCurrencyCode>{inv['currency']}</cbc:DocumentCurrencyCode>\n"
        f"  <cac:AccountingSupplierParty><cac:Party><cac:PartyIdentification><cbc:ID>{inv['supplier_vkn']}</cbc:ID></cac:PartyIdentification></cac:Party></cac:AccountingSupplierParty>\n"
        f"  <cac:AccountingCustomerParty><cac:Party><cac:PartyIdentification><cbc:ID>{customer_vkn}</cbc:ID></cac:PartyIdentification></cac:Party></cac:AccountingCustomerParty>\n"
        f"  <cac:TaxTotal><cbc:TaxAmount currencyID=\"{inv['currency']}\">{inv['tax_amount_kurus']/100:.2f}</cbc:TaxAmount></cac:TaxTotal>\n"
        f"  <cac:LegalMonetaryTotal>\n"
        f"    <cbc:TaxExclusiveAmount currencyID=\"{inv['currency']}\">{inv['tax_exclusive_kurus']/100:.2f}</cbc:TaxExclusiveAmount>\n"
        f"    <cbc:PayableAmount currencyID=\"{inv['currency']}\">{inv['payable_kurus']/100:.2f}</cbc:PayableAmount>\n"
        f"  </cac:LegalMonetaryTotal>\n"
        "</Invoice>\n"
    ).encode("utf-8")


def _write_csv(path: Path, header: list[str], rows: list[list[Any]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        w.writerows(rows)


def generate_demo_v2(out_dir: Path, seed: int = 202611) -> dict[str, Any]:
    """Deterministically generate full D01-D31 dataset, 30 XMLs, demo_scenarios.json, and DEMO-SENARYO-MATRISI.md."""
    rnd = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    xml_dir = out_dir / "xml"
    xml_dir.mkdir(exist_ok=True)

    company_vkn = _gen_valid_vkn(rnd)
    parties = [
        {"idx": i, "code": f"{i:04d}", "title": f"Demo Tedarik {i:02d} A.Ş.", "vkn": _gen_valid_vkn(rnd)}
        for i in range(1, 16)
    ]

    a_rows: list[list[str]] = []
    b_rows: list[list[str]] = []

    def add_row(target: list[list[str]], p: dict[str, Any], dt: str, doc: str, deb: int = 0, cre: int = 0, cur: str = "TRY", desc: str = "Satış faturası", title_override: str = "") -> None:
        target.append([title_override or p["title"], p["code"], p["vkn"], COMPANY, dt, doc, _tl(deb), _tl(cre), cur, "İşlendi", "Hayır", desc])

    # D01: Clean matched control group (Party 01)
    add_row(a_rows, parties[0], "10.10.2026", "DMO2026000000001", deb=100000)
    add_row(b_rows, parties[0], "10.10.2026", "DMO2026000000001", deb=100000)
    # D02: Single-sided A (Party 02)
    add_row(a_rows, parties[1], "11.10.2026", "DMO2026000000002", deb=250000)
    # D03: Digit transposition 1.234,50 vs 1.243,50 (Party 03)
    add_row(a_rows, parties[2], "12.10.2026", "DMO2026000000003", deb=123450)
    add_row(b_rows, parties[2], "12.10.2026", "DMO2026000000003", deb=124350)
    # D04: Reversed sign (Party 04)
    add_row(a_rows, parties[3], "13.10.2026", "DMO2026000000004", deb=400000)
    add_row(b_rows, parties[3], "13.10.2026", "DMO2026000000004", cre=400000)
    # D05: Duplicate in A (Party 05)
    add_row(a_rows, parties[4], "14.10.2026", "DMO2026000000005", deb=150000)
    add_row(a_rows, parties[4], "14.10.2026", "DMO2026000000005", deb=150000)
    add_row(b_rows, parties[4], "14.10.2026", "DMO2026000000005", deb=150000)
    # D06: Period shift 30.10.2026 in A -> 02.11.2026 in B (Party 06)
    add_row(a_rows, parties[5], "30.10.2026", "DMO2026000000006", deb=310000)
    add_row(b_rows, parties[5], "02.11.2026", "DMO2026000000006", deb=310000)
    # D07: EUR vs USD (Party 07)
    add_row(a_rows, parties[6], "15.10.2026", "DMO2026000000007", deb=50000, cur="EUR")
    add_row(b_rows, parties[6], "15.10.2026", "DMO2026000000007", deb=50000, cur="USD")
    # D08: Return/cancel pair (Party 08)
    add_row(a_rows, parties[7], "16.10.2026", "DMO2026000000008", deb=200000)
    add_row(a_rows, parties[7], "17.10.2026", "IAD2026000000008", cre=200000, desc="İade faturası")
    add_row(b_rows, parties[7], "16.10.2026", "DMO2026000000080", deb=100000)
    add_row(a_rows, parties[7], "16.10.2026", "DMO2026000000080", deb=100000)
    # D09: 1-to-2 combination (Party 09: 3000 vs 1000+2000 + small diff)
    add_row(a_rows, parties[8], "18.10.2026", "DMO2026000000009", deb=300000)
    add_row(b_rows, parties[8], "18.10.2026", "TAH-001", deb=100000)
    add_row(b_rows, parties[8], "18.10.2026", "TAH-002", deb=200000)
    add_row(b_rows, parties[8], "19.10.2026", "TAH-003", deb=5000)
    # D10: VAT rate diff 1200 vs 1000 (Party 10)
    add_row(a_rows, parties[9], "19.10.2026", "DMO2026000000010", deb=120000)
    add_row(b_rows, parties[9], "19.10.2026", "DMO2026000000010", deb=100000)
    # D11: Title variant repeating across 3 periods (2026-09, 2026-10, 2026-11) (Party 11)
    for m_idx, d_str in ((9, "15.09.2026"), (10, "15.10.2026"), (11, "15.11.2026")):
        add_row(a_rows, parties[10], d_str, f"DMO202600000110{m_idx}", deb=80000, title_override="Demo Tedarik 11 A.Ş.")
        add_row(b_rows, parties[10], d_str, f"DMO202600000110{m_idx}", deb=80000, title_override="DEMO TEDARİK 11 ANONİM ŞİRKETİ")
    # D12: Unexplained adjustment (Party 12)
    add_row(a_rows, parties[11], "25.10.2026", "DUZ-2026-0012", deb=41735, desc="Cari düzeltme")

    _write_csv(out_dir / "A-ekstre-3donem.csv", HEADER, a_rows)
    _write_csv(out_dir / "B-ekstre-3donem.csv", HEADER, b_rows)

    # D13: Dirty CSV file
    dirty_rows = [
        ["Demo Tedarik 13 A.Ş.", "0013", "1234567891", COMPANY, "02-10-2026", "DMO-13", "(100,00)", "0", "TRY", "İşlendi", "Hayır", "Parantez negatif + geçersiz VKN"],
        ["Demo Tedarik 13 A.Ş.", "0013", parties[12]["vkn"], COMPANY, "20261003", "DMO-14", "100,00-", "0", "TRY", "İşlendi", "Hayır", "Sonda eksi"],
        ["Demo Tedarik 13 A.Ş.", "0013", parties[12]["vkn"], COMPANY, "04.10.2026 11:20", "DMO-15", "₺ 250,00", "0", "TRY", "İşlendi", "Hayır", "TL simgesi"],
        ["Demo Tedarik 13 A.Ş.", "0013", parties[12]["vkn"], COMPANY, "05.10.2026", "DMO-16", "1.234", "0", "TRY", "İşlendi", "Hayır", "Belirsiz binlik/ondalık"],
    ]
    _write_csv(out_dir / "kirli-ekstre.csv", HEADER, dirty_rows)

    # 30 UBL-TR XML invoices covering D16-D28 + clean control invoices
    invoices_meta: list[dict[str, Any]] = []
    # 12 clean invoices
    for i in range(1, 13):
        invoices_meta.append({
            "invoice_id": f"CLN2026{i:09d}", "supplier_vkn": parties[0]["vkn"], "counterparty_title": parties[0]["title"],
            "issue_date": f"2026-10-{i:02d}", "due_date": "2026-11-15", "currency": "TRY",
            "tax_exclusive_kurus": 100000 + i * 1100, "tax_amount_kurus": ((100000 + i * 1100) * 20) // 100,
            "payable_kurus": (100000 + i * 1100) + (((100000 + i * 1100) * 20) // 100),
            "invoice_type": "SATIS", "deductible": True,
        })
    # D16: Gap (GAP2026...001 and 003 -> missing 002)
    invoices_meta.append({"invoice_id": "GAP2026000000001", "supplier_vkn": parties[1]["vkn"], "issue_date": "2026-10-05", "currency": "TRY", "tax_exclusive_kurus": 50000, "tax_amount_kurus": 10000, "payable_kurus": 60000, "invoice_type": "SATIS", "deductible": True})
    invoices_meta.append({"invoice_id": "GAP2026000000003", "supplier_vkn": parties[1]["vkn"], "issue_date": "2026-10-06", "currency": "TRY", "tax_exclusive_kurus": 50000, "tax_amount_kurus": 10000, "payable_kurus": 60000, "invoice_type": "SATIS", "deductible": True})
    # D17: Duplicate number
    invoices_meta.append({"invoice_id": "DUP2026000000001", "supplier_vkn": parties[2]["vkn"], "issue_date": "2026-10-07", "currency": "TRY", "tax_exclusive_kurus": 50000, "tax_amount_kurus": 10000, "payable_kurus": 60000, "invoice_type": "SATIS", "deductible": True})
    invoices_meta.append({"invoice_id": "DUP2026000000001", "supplier_vkn": parties[2]["vkn"], "issue_date": "2026-10-07", "currency": "TRY", "tax_exclusive_kurus": 50000, "tax_amount_kurus": 10000, "payable_kurus": 60000, "invoice_type": "SATIS", "deductible": True})
    # D18: Math error (F05)
    invoices_meta.append({"invoice_id": "MTH2026000000001", "supplier_vkn": parties[3]["vkn"], "issue_date": "2026-10-08", "currency": "TRY", "tax_exclusive_kurus": 100000, "tax_amount_kurus": 20000, "payable_kurus": 125000, "invoice_type": "SATIS", "deductible": True})
    # D19: Undefined VAT 18% (F06)
    invoices_meta.append({"invoice_id": "VAT2026000000001", "supplier_vkn": parties[4]["vkn"], "issue_date": "2026-10-09", "currency": "TRY", "tax_exclusive_kurus": 100000, "tax_amount_kurus": 18000, "payable_kurus": 118000, "invoice_type": "SATIS", "vat_rate": 18, "deductible": None})
    # D20: Future date (F08)
    invoices_meta.append({"invoice_id": "FUT2026000000001", "supplier_vkn": parties[5]["vkn"], "issue_date": "2026-12-20", "currency": "TRY", "tax_exclusive_kurus": 50000, "tax_amount_kurus": 10000, "payable_kurus": 60000, "invoice_type": "SATIS", "deductible": True})
    # D21: Return > original (F09)
    invoices_meta.append({"invoice_id": "IAD2026000000001", "supplier_vkn": parties[0]["vkn"], "issue_date": "2026-10-15", "currency": "TRY", "tax_exclusive_kurus": 300000, "tax_amount_kurus": 60000, "payable_kurus": 360000, "invoice_type": "IADE", "ref_invoice_id": "CLN2026000000001", "deductible": False})
    # D22: Unrecorded invoice (F10)
    invoices_meta.append({"invoice_id": "UNR2026000000001", "supplier_vkn": parties[6]["vkn"], "issue_date": "2026-10-16", "currency": "TRY", "tax_exclusive_kurus": 75000, "tax_amount_kurus": 15000, "payable_kurus": 90000, "invoice_type": "SATIS", "deductible": True})
    # D24: FX mismatch (F12)
    invoices_meta.append({"invoice_id": "FXM2026000000001", "supplier_vkn": parties[7]["vkn"], "issue_date": "2026-10-17", "currency": "EUR", "tax_exclusive_kurus": 100000, "tax_amount_kurus": 0, "payable_kurus": 100000, "fx_rate": 36.0, "try_equivalent_kurus": 3000000, "invoice_type": "SATIS", "deductible": None})
    # D25: MAD anomaly (6 normal + 1 outlier for Party 14)
    for k in range(1, 7):
        ex = 100000 + k * 700
        invoices_meta.append({"invoice_id": f"ANM2026{k:09d}", "supplier_vkn": parties[13]["vkn"], "issue_date": f"2026-10-{10+k:02d}", "currency": "TRY", "tax_exclusive_kurus": ex, "tax_amount_kurus": 0, "payable_kurus": ex, "invoice_type": "SATIS", "deductible": False})
    invoices_meta.append({"invoice_id": "ANM2026000000007", "supplier_vkn": parties[13]["vkn"], "issue_date": "2026-10-18", "currency": "TRY", "tax_exclusive_kurus": 2500000, "tax_amount_kurus": 0, "payable_kurus": 2500000, "invoice_type": "SATIS", "deductible": False})
    # D26: Overdue open invoice (F16) + D27 Ba-Bs above threshold (Party 15: 600,000 kuruş > 500,000)
    invoices_meta.append({"invoice_id": "OVD2026000000001", "supplier_vkn": parties[14]["vkn"], "issue_date": "2026-09-01", "due_date": "2026-09-20", "currency": "TRY", "tax_exclusive_kurus": 600000, "tax_amount_kurus": 120000, "payable_kurus": 720000, "invoice_type": "SATIS", "deductible": True})

    for idx, inv in enumerate(invoices_meta, 1):
        (xml_dir / f"inv_{idx:02d}.xml").write_bytes(_make_ubl_xml(inv, company_vkn))

    # Write faturalar.xlsx
    with xlsxwriter.Workbook(out_dir / "faturalar.xlsx", {"strings_to_formulas": False}) as book:
        ws = book.add_worksheet("Faturalar")
        ws.write_row(0, 0, ["Fatura No", "VKN", "Tarih", "Para Birimi", "Matrah", "KDV", "Toplam", "Tür"])
        for idx, inv in enumerate(invoices_meta, 1):
            ws.write_row(idx, 0, [inv["invoice_id"], inv["supplier_vkn"], inv["issue_date"], inv["currency"],
                                  inv["tax_exclusive_kurus"] / 100, inv["tax_amount_kurus"] / 100, inv["payable_kurus"] / 100, inv["invoice_type"]])

    # D29: Bank CSV (full match, partial, unmatched)
    bank_rows = [
        ["2026-10-03", "TRY", str(invoices_meta[0]["payable_kurus"]), f"Havale {invoices_meta[0]['invoice_id']} {parties[0]['title']}"],
        ["2026-10-05", "TRY", "50000", f"Kısmi ödeme {invoices_meta[1]['invoice_id']} {parties[0]['title']}"],
        ["2026-10-20", "TRY", "98765", "Tanımsız banka hareketi"],
    ]
    _write_csv(out_dir / "banka.csv", ["Tarih", "Para birimi", "Tutar (kuruş)", "Açıklama"], bank_rows)

    # D28 & D15 JSON artifacts
    (out_dir / "kdv2-giris.json").write_text(json.dumps({"period": "2026-10", "declared_kdv_kurus": 400000}, indent=2), encoding="utf-8")
    (out_dir / "karsi-taraf-yanit.json").write_text(json.dumps([
        {"token": "0002", "decision": "onay", "reported_amount_kurus": 250000},
        {"token": "0003", "decision": "itiraz", "reported_amount_kurus": 124350, "note": "Rakam farkı"},
    ], ensure_ascii=False, indent=2), encoding="utf-8")

    # D31: Legacy single-blob SQLite DB for migration test
    legacy_db = out_dir / "eski-tek-blob.sqlite3"
    legacy_db.unlink(missing_ok=True)
    transaction(legacy_db, lambda s: s["sources"].setdefault("leg1", {
        "id": "leg1", "name": "eski.csv", "sheet": "CSV", "heading": 1, "digest": "abc", "mode": "Örnek veri",
        "spec": {"kind": "movement"}, "mapping": {"title": 0}, "header": ["Unvan"],
        "rows": [{"number": 2, "values": {"title": parties[0]["title"]}, "raw": [parties[0]["title"]]}],
    }), write=True)

    scenarios = [
        {"id": "D01", "area": "mutabakat", "title": "Tam eşleşen kontrol grubu (0001)", "expected": "0 bulgu"},
        {"id": "D02", "area": "mutabakat", "title": "Tek taraflı belge (0002)", "expected": "tek_tarafli_belge (kanıtlı)"},
        {"id": "D03", "area": "mutabakat", "title": "Rakam yer değiştirme (0003)", "expected": "tutar_farki (1234,50 vs 1243,50)"},
        {"id": "D04", "area": "mutabakat", "title": "Ters işaret (0004)", "expected": "ters_isaret (kanıtlı)"},
        {"id": "D05", "area": "mutabakat", "title": "Mükerrer kayıt (0005)", "expected": "mukerrer_belge (kanıtlı)"},
        {"id": "D06", "area": "ay_devri", "title": "Dönem kayması (0006: 30.10 -> 02.11)", "expected": "donem_kaymasi (kanıtlı)"},
        {"id": "D07", "area": "mutabakat", "title": "EUR vs USD (0007)", "expected": "Kapsam karşılaştırılamıyor"},
        {"id": "D08", "area": "mutabakat", "title": "İade/iptal çifti (0008)", "expected": "Net sıfır çift"},
        {"id": "D09", "area": "mutabakat", "title": "1'e 2 kombinasyon (0009)", "expected": "bire_cok_toplam (olası)"},
        {"id": "D10", "area": "mutabakat", "title": "KDV oranı farkı (0010)", "expected": "kdv_orani_farki (olası)"},
        {"id": "D11", "area": "ogrenme", "title": "Unvan varyantı 3 dönem (0011)", "expected": "Kanonik unvan eşleşmesi / kural önerisi"},
        {"id": "D12", "area": "mutabakat", "title": "Açıklanamayan fark (0012)", "expected": "Açıklanamayan Fark Raporu + mali müşavir uyarısı"},
        {"id": "D13", "area": "intake", "title": "Kirli dosya (parantez, ₺, VKN, 1.234)", "expected": "Belirsiz 1.234 reddedilir, diğerleri temizlenir"},
        {"id": "D14", "area": "paket", "title": "Yanıtsız paket + geçmiş hedef tarihi", "expected": "eskalasyon gerekli"},
        {"id": "D15", "area": "paket", "title": "Karşı taraf yanıtı (onay + itiraz)", "expected": "tutar uyuşmazlığı işaretlenir"},
        {"id": "D16", "area": "fatura", "title": "Fatura sıra boşluğu (F02)", "expected": "F02 (eksik GAP2026000000002)"},
        {"id": "D17", "area": "fatura", "title": "Mükerrer fatura no (F03)", "expected": "F03 (hata, kanıtlı)"},
        {"id": "D18", "area": "fatura", "title": "Matematik hatası (F05)", "expected": "F05 (hata, kanıtlı)"},
        {"id": "D19", "area": "fatura", "title": "Tanımsız KDV %18 (F06)", "expected": "F06 (hata, kanıtlı)"},
        {"id": "D20", "area": "fatura", "title": "Gelecek tarihli fatura (F08)", "expected": "F08 (hata, kanıtlı)"},
        {"id": "D21", "area": "fatura", "title": "Asıldan büyük iade (F09)", "expected": "F09 (hata, kanıtlı)"},
        {"id": "D22", "area": "fatura", "title": "Kayıtsız fatura (F10)", "expected": "F10 (hata, kanıtlı)"},
        {"id": "D23", "area": "fatura", "title": "Faturasız kayıt (F11)", "expected": "F11 (uyarı, kanıtlı)"},
        {"id": "D24", "area": "fatura", "title": "Kur uyumsuzluğu (F12)", "expected": "F12 (hata, kanıtlı)"},
        {"id": "D25", "area": "fatura", "title": "Tutar anomalisi MAD (F14)", "expected": "F14 (uyarı, olası)"},
        {"id": "D26", "area": "yaslandirma", "title": "Vadesi geçmiş açık fatura (F16)", "expected": "F16 (uyarı, kanıtlı)"},
        {"id": "D27", "area": "babs", "title": "Ba-Bs eşik üstü/altı (F17)", "expected": "F17 (bilgi, TRY ayrı)"},
        {"id": "D28", "area": "kdv", "title": "KDV beyan farkı (F18)", "expected": "F18 + belirsiz bayrak ayrı"},
        {"id": "D29", "area": "banka", "title": "Üçlü eşleştirme (tam/kısmi/eşleşmeyen)", "expected": "3 durum da ayrışır"},
        {"id": "D30", "area": "hizmet", "title": "Hizmet gideri kapanış sonrası ücret", "expected": "Mevcut örnek mantığı korunur"},
        {"id": "D31", "area": "depolama", "title": "v2 yedek bozulma reddi + legacy göç", "expected": "Tamper reddi + eşit satır sayısı"},
    ]

    meta_out = {
        "seed": seed,
        "company": COMPANY,
        "company_vkn": company_vkn,
        "vkn_warning": VKN_WARNING,
        "xml_count": len(invoices_meta),
        "invoices": invoices_meta,
        "scenarios": scenarios,
        "walkthrough_12_steps": [
            {"step": i + 1, "scenario_id": s["id"], "title": s["title"], "expected": s["expected"], "area": s["area"]}
            for i, s in enumerate(scenarios[:12])
        ],
    }
    (out_dir / "demo_scenarios.json").write_text(json.dumps(meta_out, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# Demo Senaryo Matrisi (KURGUSAL VERİ)",
        "",
        f"> **Uyarı:** {VKN_WARNING}",
        f"- Şirket: `{COMPANY}` · Tohum: `{seed}` · UBL-TR XML: `{len(invoices_meta)}` adet",
        "",
        "| ID | Alan | Senaryo | Beklenen Sonuç |",
        "|---|---|---|---|",
    ]
    for s in scenarios:
        md_lines.append(f"| `{s['id']}` | {s['area']} | {s['title']} | {s['expected']} |")
    (out_dir / "DEMO-SENARYO-MATRISI.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return {"out_dir": str(out_dir), "xml_count": len(invoices_meta), "scenario_count": len(scenarios),
            "digest": fingerprint((out_dir / "demo_scenarios.json").read_bytes())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Faz D deterministik anonim demo veri üreticisi")
    parser.add_argument("--seed", type=int, default=202611)
    parser.add_argument("--out", type=Path, default=Path("examples/demo_v2"))
    args = parser.parse_args()
    print(json.dumps(generate_demo_v2(args.out, args.seed), ensure_ascii=False, indent=2))
