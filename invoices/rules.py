"""Configurable invoice & compliance rules loaded from rules.json (no hardcoded legislation)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).resolve().parent.parent / "rules.json"

INVOICE_CLOSURE_CATEGORIES: dict[str, str] = {
    "fatura_duzeltildi": "Fatura düzeltildi",
    "iptal_iade_kapandi": "İptal / iade ile kapandı",
    "kayit_eklendi": "Kayıt eklendi",
    "gerekceli_kabul": "Gerekçeli kabul",
    "gereksiz_uyari": "Gereksiz uyarı",
}


def load_rules(path: str | Path | None = None) -> dict[str, Any]:
    """Load configurable thresholds, VAT rate list, invoice regex, and aging buckets from rules.json."""
    target = Path(path) if path else RULES_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "vat_rates" not in data:
        raise ValueError("rules.json biçimi geçersiz.")
    return data
