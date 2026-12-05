"""Phase 3.1: Seeded synthetic reconciliation dataset generator (>= 200 rows, all 1.2 difference types).

Sentetik veridir, piyasa doğrulaması değildir.
"""

import argparse
import csv
from datetime import date
from pathlib import Path
import random

COMPANY = "Sentetik Pilot A.Ş."
HEADER = [
    "Unvan", "Cari kod", "Vergi numarası", "Şirket", "Kayıt tarihi", "Belge numarası",
    "Borç", "Alacak", "Para birimi", "İşlem durumu", "Devir kaydı", "Açıklama",
]
SECTORS = [
    "Tekstil", "Lojistik", "Gıda", "İnşaat", "Plastik", "Yazılım", "Ambalaj", "Makine",
    "Kimya", "Mobilya", "Otomotiv", "Matbaa", "Enerji", "Elektronik", "Medikal", "Tarım",
]


def _tl(kurus):
    sign = "-" if kurus < 0 else ""
    k = abs(kurus)
    return sign + f"{k // 100:,}".replace(",", ".") + f",{k % 100:02d}"


def _row(title, account, vkn, d, doc, debit=0, credit=0, cur="TRY", opening="Hayır", desc="Satış faturası"):
    return {
        "title": title, "account": account, "vkn": vkn, "date": d, "doc": doc,
        "debit": debit, "credit": credit, "cur": cur, "opening": opening, "desc": desc,
    }


def generate_benchmark_dataset(seed=202601, party_count=45):
    """Generate >= 250-row A/B reconciliation pair with known injected ground-truth labels for every 1.2 category."""
    rnd = random.Random(seed)
    parties = [
        {
            "n": i,
            "title": f"{SECTORS[(i - 1) % len(SECTORS)]} Sentetik-{i:02d} {'A.Ş.' if i % 2 else 'Ltd. Şti.'}",
            "account": f"{2000 + i:05d}",
            "vkn": f"88{i:08d}",
        }
        for i in range(1, party_count + 1)
    ]

    a_rows = []
    doc_seq = 1000
    for p in parties:
        t, ac, vk = p["title"], p["account"], p["vkn"]
        a_rows.append(_row(t, ac, vk, date(2026, 10, 1), "DEVIR-2026", debit=rnd.randrange(200000, 3000000), opening="Evet", desc="Devir"))
        total = 0
        for _ in range(rnd.randint(4, 6)):
            doc_seq += 1
            amt = rnd.randrange(150000, 8500000)
            total += amt
            a_rows.append(_row(t, ac, vk, date(2026, 10, rnd.randint(1, 27)), f"FTR-2026-{doc_seq:06d}", debit=amt, desc="Satış faturası"))
        doc_seq += 1
        a_rows.append(_row(t, ac, vk, date(2026, 10, rnd.randint(5, 28)), f"TAH-2026-{doc_seq:06d}", credit=(total // 3) // 100 * 100, desc="Tahsilat"))

    b_rows = [dict(r) for r in a_rows]
    truth = {}  # account -> expected primary_type

    def first(rows, acc, prefix):
        return next(r for r in rows if r["account"] == acc and r["doc"].startswith(prefix))

    # Inject 2-3 instances of EVERY difference category (total 22 injected parties, 23 clean matched parties)
    # 1. tek_taraf_a (3 parties: 1, 2, 3)
    for idx in (1, 2, 3):
        acc = parties[idx - 1]["account"]
        r = first(b_rows, acc, "FTR")
        b_rows.remove(r)
        truth[acc] = "tek_taraf_a"

    # 2. tek_taraf_b (3 parties: 4, 5, 6)
    for idx in (4, 5, 6):
        p = parties[idx - 1]
        b_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 10, 18), f"TAH-2026-99{idx:03d}", credit=750000 + idx * 10000, desc="Tahsilat"))
        truth[p["account"]] = "tek_taraf_b"

    # 3. farkli_tutar (3 parties: 7, 8, 9 — including transposition)
    for idx in (7, 8, 9):
        acc = parties[idx - 1]["account"]
        ra, rb = first(a_rows, acc, "FTR"), first(b_rows, acc, "FTR")
        if idx == 7:
            ra["debit"], rb["debit"] = 1845000, 1854000
        else:
            rb["debit"] = ra["debit"] + 45000 * idx
        truth[acc] = "farkli_tutar"

    # 4. ters_isaret (2 parties: 10, 11)
    for idx in (10, 11):
        acc = parties[idx - 1]["account"]
        rb = first(b_rows, acc, "FTR")
        amt = rb["debit"]
        rb["debit"], rb["credit"] = 0, amt
        truth[acc] = "ters_isaret"

    # 5. mukerrer (2 parties: 12, 13)
    for idx in (12, 13):
        acc = parties[idx - 1]["account"]
        ra = first(a_rows, acc, "FTR")
        a_rows.append(dict(ra))
        truth[acc] = "mukerrer"

    # 6. donem_kaymasi (2 parties: 14, 15)
    for idx in (14, 15):
        p = parties[idx - 1]
        doc = f"FTR-2026-88{idx:03d}"
        amt = 2100000 + idx * 50000
        a_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 10, 30), doc, debit=amt))
        b_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 11, 2), doc, debit=amt))
        truth[p["account"]] = "donem_kaymasi"

    # 7. farkli_para_birimi (2 parties: 16, 17)
    for idx in (16, 17):
        acc = parties[idx - 1]["account"]
        for r in b_rows:
            if r["account"] == acc:
                r["cur"] = "EUR"
        truth[acc] = "farkli_para_birimi"

    # 8. iade_iptal_cifti (2 parties: 18, 19)
    for idx in (18, 19):
        p = parties[idx - 1]
        a_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 10, 11), f"FTR-2026-77{idx:03d}", debit=1500000, desc="Satış faturası"))
        a_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 10, 14), f"IAD-2026-77{idx:03d}", credit=1500000, desc="İade faturası"))
        truth[p["account"]] = "iade_iptal_cifti"

    # 9. kombinasyon (2 parties: 20, 21 — 2 rows and 3 rows)
    p20 = parties[19]
    b_rows.append(_row(p20["title"], p20["account"], p20["vkn"], date(2026, 10, 20), "TAH-2026-66001", credit=120000, desc="Tahsilat"))
    b_rows.append(_row(p20["title"], p20["account"], p20["vkn"], date(2026, 10, 21), "TAH-2026-66002", credit=45500, desc="Tahsilat"))
    truth[p20["account"]] = "kombinasyon"

    p21 = parties[20]
    b_rows.append(_row(p21["title"], p21["account"], p21["vkn"], date(2026, 10, 20), "TAH-2026-66003", credit=80000, desc="Tahsilat"))
    b_rows.append(_row(p21["title"], p21["account"], p21["vkn"], date(2026, 10, 21), "TAH-2026-66004", credit=35000, desc="Tahsilat"))
    b_rows.append(_row(p21["title"], p21["account"], p21["vkn"], date(2026, 10, 22), "TAH-2026-66005", credit=12500, desc="Tahsilat"))
    truth[p21["account"]] = "kombinasyon"

    # 10. aciklanamiyor (2 parties: 22, 23)
    for idx in (22, 23):
        p = parties[idx - 1]
        a_rows.append(_row(p["title"], p["account"], p["vkn"], date(2026, 10, 26), f"DUZ-2026-55{idx:03d}", debit=31250 + idx * 100, desc="Cari düzeltme"))
        truth[p["account"]] = "aciklanamiyor"

    rnd.shuffle(b_rows)
    return a_rows, b_rows, truth


def write_csv_rows(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([
                r["title"], r["account"], r["vkn"], COMPANY, r["date"].strftime("%d.%m.%Y"),
                r["doc"], _tl(r["debit"]), _tl(r["credit"]), r["cur"], "İşlendi", r["opening"], r["desc"],
            ])


def main():
    parser = argparse.ArgumentParser(description="Sentetik cari ekstre benchmark verisi üretici")
    parser.add_argument("--seed", type=int, default=202601)
    parser.add_argument("--out", type=Path, default=Path("examples/benchmark"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    a_rows, b_rows, truth = generate_benchmark_dataset(args.seed)
    write_csv_rows(args.out / "BENCH-kaynak-A.csv", a_rows)
    write_csv_rows(args.out / "BENCH-kaynak-B.csv", b_rows)
    with open(args.out / "BENCH-truth.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["cari_kod", "beklenen_tur"])
        for acc, kind in sorted(truth.items()):
            w.writerow([acc, kind])
    print(f"Sentetik benchmark üretildi (seed={args.seed}): A={len(a_rows)} satır, B={len(b_rows)} satır, etiketli={len(truth)}")


if __name__ == "__main__":
    main()
