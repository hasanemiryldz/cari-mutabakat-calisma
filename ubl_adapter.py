"""Phase 4.2 (Opsiyonel): UBL-TR e-Fatura XML adaptör arayüzü.

Gerçek örnek UBL-TR XML dosyası sağlanmadığı için alan adları tahmin edilmemiştir.
Yalnızca adaptör sözleşmesi ve test iskeleti tanımlanır.
"""

from abc import ABC, abstractmethod


class UblTrAdapter(ABC):
    """Abstract adapter contract for importing UBL-TR e-Fatura XML documents into normalized source rows."""

    @abstractmethod
    def can_handle(self, filename: str, raw_bytes: bytes) -> bool:
        """Return True if the file is a supported UBL-TR XML invoice."""

    @abstractmethod
    def parse_rows(self, filename: str, raw_bytes: bytes) -> list[dict]:
        """Parse XML bytes into normalized movement rows (integer kuruş amounts, ISO dates)."""


class UnimplementedUblTrAdapter(UblTrAdapter):
    def can_handle(self, filename: str, raw_bytes: bytes) -> bool:
        return filename.lower().endswith(".xml")

    def parse_rows(self, filename: str, raw_bytes: bytes) -> list[dict]:
        raise NotImplementedError(
            "UBL-TR XML içe aktarma adaptörü gerçek örnek XML dosyası ile doğrulanmadan etkinleştirilmez."
        )
