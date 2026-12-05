"""Prompt 2 (Madde 8): Logo, Mikro, Netsis, Zirve ve Paraşüt cari ekstre şablonları ve örnek dosya üreteci."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from core.parsing import normalized

ERP_PROFILES: dict[str, dict[str, Any]] = {
    "logo": {
        "id": "logo",
        "name": "Logo Tiger / GO",
        "encoding": "utf-8-sig",
        "delimiter": ";",
        "headers": {
            "account": ["cari hesap kodu", "ch kodu"],
            "title": ["cari hesap ünvanı", "cari hesap unvanı", "ch ünvanı"],
            "tax_id": ["vergi kimlik no", "vergi no"],
            "date": ["tarih", "işlem tarihi"],
            "voucher": ["fiş no", "mahsup no"],
            "document": ["belge no", "fatura no"],
            "description": ["açıklama", "satır açıklaması"],
            "debit": ["borç tutarı", "borç"],
            "credit": ["alacak tutarı", "alacak"],
            "currency": ["döviz türü", "işlem dövizi"],
        },
        "canonical_header": [
            "Cari Hesap Kodu", "Cari Hesap Ünvanı", "Vergi Kimlik No", "Tarih",
            "Fiş No", "Belge No", "Açıklama", "Borç Tutarı", "Alacak Tutarı", "Döviz Türü",
        ],
    },
    "mikro": {
        "id": "mikro",
        "name": "Mikro Yazılım (Jump / Fly)",
        "encoding": "cp1254",
        "delimiter": ";",
        "headers": {
            "account": ["cari kodu", "cha_kod"],
            "title": ["cari ismi", "cari unvanı"],
            "tax_id": ["vergi no", "vkn"],
            "date": ["evrak tarihi", "cha_tarihi"],
            "document": ["evrak seri-sıra", "evrak no"],
            "description": ["cinsi", "açıklama"],
            "debit": ["borç", "borç meblağ"],
            "credit": ["alacak", "alacak meblağ"],
            "currency": ["döviz cinsi", "döviz"],
        },
        "canonical_header": [
            "Cari Kodu", "Cari İsmi", "Vergi No", "Evrak Tarihi",
            "Evrak Seri-Sıra", "Cinsi", "Borç", "Alacak", "Döviz Cinsi",
        ],
    },
    "netsis": {
        "id": "netsis",
        "name": "Logo Netsis",
        "encoding": "utf-8-sig",
        "delimiter": ";",
        "headers": {
            "account": ["CARI_KOD", "CARIKOD", "cari_kod"],
            "title": ["CARI_ISIM", "CARIISIM", "cari_isim"],
            "tax_id": ["VERGI_NUMARASI", "VERGINO", "vergi_numarasi"],
            "date": ["TARIH", "tarih"],
            "document": ["FISNO", "BELGE_NO", "fisno"],
            "description": ["ACIKLAMA", "aciklama"],
            "debit": ["BORC", "borc"],
            "credit": ["ALACAK", "alacak"],
            "currency": ["DOVIZ_TIPI", "DOVIZ", "doviz_tipi"],
        },
        "canonical_header": [
            "CARI_KOD", "CARI_ISIM", "VERGI_NUMARASI", "TARIH",
            "FISNO", "ACIKLAMA", "BORC", "ALACAK", "DOVIZ_TIPI",
        ],
    },
    "zirve": {
        "id": "zirve",
        "name": "Zirve Yazılım",
        "encoding": "utf-8-sig",
        "delimiter": ";",
        "headers": {
            "account": ["hesap kodu", "cari kodu"],
            "title": ["hesap adı", "cari adı"],
            "tax_id": ["vkn/tckn", "vergi kimlik"],
            "date": ["fiş tarihi", "evrak tarihi"],
            "document": ["evrak no", "belge numarası"],
            "description": ["açıklama"],
            "debit": ["borç (tl)", "borç"],
            "credit": ["alacak (tl)", "alacak"],
            "currency": ["para birimi", "döviz"],
        },
        "canonical_header": [
            "Hesap Kodu", "Hesap Adı", "VKN/TCKN", "Fiş Tarihi",
            "Evrak No", "Açıklama", "Borç (TL)", "Alacak (TL)", "Para Birimi",
        ],
    },
    "parasut": {
        "id": "parasut",
        "name": "Paraşüt",
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "headers": {
            "account": ["müşteri/tedarikçi kodu", "iletişim kodu"],
            "title": ["müşteri/tedarikçi adı", "üye unvanı"],
            "tax_id": ["vkn / tckn", "vergi numarası"],
            "date": ["işlem tarihi", "düzenleme tarihi"],
            "document": ["fatura numarası", "belge no"],
            "description": ["açıklama", "işlem türü"],
            "debit": ["borç"],
            "credit": ["alacak"],
            "currency": ["döviz", "para birimi"],
        },
        "canonical_header": [
            "Müşteri/Tedarikçi Kodu", "Müşteri/Tedarikçi Adı", "VKN / TCKN", "İşlem Tarihi",
            "Fatura Numarası", "Açıklama", "Borç", "Alacak", "Döviz",
        ],
    },
}


def list_erp_profiles() -> list[dict[str, Any]]:
    """Return metadata for all 5 supported Turkish ERP export profiles."""
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "encoding": p["encoding"],
            "delimiter": p["delimiter"],
            "canonical_header": p["canonical_header"],
        }
        for p in ERP_PROFILES.values()
    ]


def detect_erp_and_map(header: list[str], preferred_erp: str = "") -> dict[str, Any]:
    """Detect best matching ERP profile from column headers and build field->index mapping."""
    norm_cols = [normalized(c) for c in header]
    best_id = ""
    best_score = -1
    best_map: dict[str, int] = {}

    candidates = [ERP_PROFILES[preferred_erp]] if preferred_erp in ERP_PROFILES else list(ERP_PROFILES.values())
    for prof in candidates:
        mapping: dict[str, int] = {}
        used: set[int] = set()
        exact_hits = 0
        norm_canon = [normalized(x) for x in prof["canonical_header"]]
        for c in norm_cols:
            if c in norm_canon:
                exact_hits += 2
        for field, aliases in prof["headers"].items():
            norm_aliases = [normalized(a) for a in aliases]
            idx = next((i for i, col in enumerate(norm_cols) if i not in used and col in norm_aliases), -1)
            if idx >= 0:
                mapping[field] = idx
                used.add(idx)
        score = len(mapping) * 10 + exact_hits
        if score > best_score:
            best_score = score
            best_id = prof["id"]
            best_map = mapping

    return {
        "erp_id": best_id,
        "erp_name": ERP_PROFILES[best_id]["name"] if best_id else "",
        "mapping": best_map,
    }


def generate_erp_sample_pair(erp_id: str, save_dir: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Generate fictional A and B export files in the exact column format of the requested ERP."""
    if erp_id not in ERP_PROFILES:
        raise ValueError(f"Desteklenmeyen ERP şablonu: {erp_id}")
    prof = ERP_PROFILES[erp_id]
    hdr = prof["canonical_header"]
    sep = prof["delimiter"]
    enc = prof["encoding"]

    def make_row(code: str, title: str, vkn: str, dt: str, doc: str, desc: str, deb: str, cred: str, cur: str) -> list[str]:
        if erp_id == "logo":
            return [code, title, vkn, dt, "FIS-" + doc[-2:], doc, desc, deb, cred, cur]
        return [code, title, vkn, dt, doc, desc, deb, cred, cur]

    rows_a = [
        hdr,
        make_row("120.01.001", "Kurgusal Anadolu Gıda A.Ş.", "1234567890", "05.10.2026", "FAT-2026-01", "Ekim mal satışı", "1.250,00", "0,00", "TRY"),
        make_row("120.01.002", "Kurgusal Marmara Lojistik Ltd.", "9876543210", "14.10.2026", "FAT-2026-02", "Nakliye hizmeti", "3.400,00", "0,00", "TRY"),
    ]
    rows_b = [
        hdr,
        make_row("120.01.001", "Kurgusal Anadolu Gıda A.Ş.", "1234567890", "05.10.2026", "FAT-2026-01", "Karşı ekstre", "1.250,00", "0,00", "TRY"),
        make_row("120.01.002", "Kurgusal Marmara Lojistik Ltd.", "9876543210", "14.10.2026", "FAT-2026-02", "Karşı ekstre", "3.100,00", "0,00", "TRY"),
    ]
    raw_a = ("\n".join(sep.join(r) for r in rows_a) + "\n").encode(enc)
    raw_b = ("\n".join(sep.join(r) for r in rows_b) + "\n").encode(enc)

    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)
        (save_dir / f"{erp_id.upper()}-ornek-A.csv").write_bytes(raw_a)
        (save_dir / f"{erp_id.upper()}-ornek-B.csv").write_bytes(raw_b)

    return (
        {"name": f"{erp_id}-A.csv", "header": hdr, "data_b64": base64.b64encode(raw_a).decode("ascii")},
        {"name": f"{erp_id}-B.csv", "header": hdr, "data_b64": base64.b64encode(raw_b).decode("ascii")},
    )
