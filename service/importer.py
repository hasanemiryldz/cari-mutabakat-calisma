import re

from file_reader import day, money, normalized

FIELDS = {
    "charges": ["Abonelik", "Fatura No", "Fatura Tarihi", "Dönem Başlangıcı", "Dönem Bitişi",
                "Ücret Türü", "Tutar", "Para Birimi", "Vergi Hariç", "KDV", "Diğer Vergiler", "Toplam", "Açıklama"],
    "closures": ["Abonelik", "Kapanış Tarihi", "Teyit", "Belge", "Sorumlu", "Birim", "Açıklama"],
    "services": ["Abonelik", "Birim", "Sorumlu", "Durum", "Güncellik Tarihi", "Açıklama"],
}
REQUIRED = {"charges": FIELDS["charges"][:8], "closures": FIELDS["closures"][:4],
            "services": ["Abonelik", "Güncellik Tarihi"]}
AMOUNTS = {"Tutar", "Vergi Hariç", "KDV", "Diğer Vergiler", "Toplam"}
DATES = {"Fatura Tarihi", "Dönem Başlangıcı", "Dönem Bitişi", "Kapanış Tarihi", "Güncellik Tarihi"}
TYPES = ["Aylık hizmet bedeli", "Kıst ücret", "Cihaz taksiti", "Taahhüt sonlandırma bedeli",
         "Önceki dönem farkı", "Vergi veya diğer ücret", "Sınıflandırılamayan"]


def validate(kind, header, rows, mapping):
    indices = [mapping.get(field) for field in REQUIRED[kind]]
    if any(not isinstance(i, int) or not 0 <= i < len(header) for i in indices):
        raise ValueError("Zorunlu sütunları eşleştirin.")
    used = list(mapping.values())
    if len(set(used)) != len(used) or any(not isinstance(i, int) or not 0 <= i < len(header) for i in used):
        raise ValueError("Her kaynak sütunu bir kez eşleştirin.")
    good, errors, skipped = [], [], []
    for number, cells, formula in rows:
        if not any(x is not None and str(x).strip() for x in cells):
            continue
        def cell(index):
            return cells[index] if index < len(cells) else None

        raw = {key: cell(i) for key, i in mapping.items()}
        if any(normalized(x) in {"toplam", "ara toplam", "genel toplam", "yekün"}
               for x in (raw.get("Abonelik"), raw.get("Fatura No"), raw.get("Ücret Türü"))):
            skipped.append(number)
            continue
        try:
            if formula:
                raise ValueError("Formül var. Dosyayı değerler olarak kaydedin.")
            row = {}
            for key, value in raw.items():
                if value is None or not str(value).strip():
                    continue
                if key in DATES:
                    row[key] = day(value)
                elif key in AMOUNTS:
                    try:
                        row[key] = money(value)
                    except ValueError as exc:
                        raise ValueError(f"{key}: {exc}") from exc
                else:
                    if key == "Abonelik" and isinstance(value, (int, float)) and (
                        len(str(int(value))) > 15 or int(value) != value
                    ):
                        raise ValueError("Abonelik numarasını Excel'de metin olarak kaydedin.")
                    row[key] = str(value).strip()
            required_values = {
                "charges": ["Abonelik", "Fatura No", "Fatura Tarihi", "Tutar", "Para Birimi"],
                "closures": ["Abonelik", "Teyit"],
                "services": REQUIRED["services"],
            }
            for key in required_values[kind]:
                if key not in row:
                    raise ValueError(f"{key} eksik.")
            if kind == "charges":
                row["Para Birimi"] = row["Para Birimi"].upper()
                if row["Para Birimi"] in ("TL", "₺"):
                    row["Para Birimi"] = "TRY"
                if not re.fullmatch("[A-Z]{3}", row["Para Birimi"]):
                    raise ValueError("Para birimini üç harfli kod olarak girin.")
                if row.get("Dönem Başlangıcı") and row.get("Dönem Bitişi") and row["Dönem Başlangıcı"] > row["Dönem Bitişi"]:
                    raise ValueError("Hizmet dönemi başlangıcı bitişten sonra.")
            if kind == "closures" and normalized(row["Teyit"]) not in {"teyitli", "teyitsiz"}:
                raise ValueError("Teyit alanına Teyitli veya Teyitsiz yazın.")
            extras = {f"{header[i]} [{i+1}]": str(value) for i, value in enumerate(cells)
                      if i not in used and value is not None and str(value).strip()}
            good.append({"number": number, "values": row, "extra": extras})
        except ValueError as exc:
            errors.append({"number": number, "error": str(exc)})
    return good, errors, skipped
