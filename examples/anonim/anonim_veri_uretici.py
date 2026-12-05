"""Kurgusal ve anonim cari ekstre çifti üretir (A: bizim defter, B: karşı taraf / ikinci kaynak).

Tüm unvanlar, vergi numaraları ve belge numaraları uydurmadır. Bilinen (etiketli) farklar enjekte edilir,
böylece bir sınıflandırıcının doğruluğu ölçülebilir. Gerçek veri değildir, piyasa doğrulaması sayılmaz.

Kullanım:  python anonim_veri_uretici.py --seed 2026 --out .
"""
import argparse
import csv
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

COMPANY = "Örnek Şirket"
HEADER = ["Unvan", "Cari kod", "Vergi numarası", "Şirket", "Kayıt tarihi", "Belge numarası", "Borç", "Alacak",
          "Para birimi", "İşlem durumu", "Devir kaydı", "Açıklama"]
SECTORS = ["Tekstil", "Lojistik", "Gıda", "İnşaat", "Plastik", "Yazılım", "Ambalaj", "Makine", "Kimya", "Mobilya",
           "Otomotiv", "Matbaa"]
SUFFIX = ["A.Ş.", "Ltd. Şti."]
PERIOD = (date(2026, 10, 1), date(2026, 10, 31))


def tl(kurus):
    sign = "-" if kurus < 0 else ""
    kurus = abs(kurus)
    return sign + f"{kurus // 100:,}".replace(",", ".") + f",{kurus % 100:02d}"


def row(title, account, vkn, d, doc, debit=0, credit=0, cur="TRY", opening="Hayır", desc=""):
    return {"title": title, "account": account, "vkn": vkn, "date": d, "doc": doc, "debit": debit,
            "credit": credit, "cur": cur, "opening": opening, "desc": desc}


def build(seed):
    rnd = random.Random(seed)
    parties = []
    for i in range(1, 25):
        parties.append({"n": i, "title": f"{SECTORS[(i - 1) % len(SECTORS)]} Örnek-{i:02d} {SUFFIX[i % 2]}",
                        "account": f"{100 + i:05d}", "vkn": f"99{i:08d}"})
    a, counter = [], 100
    for p in parties:
        t, ac, vk = p["title"], p["account"], p["vkn"]
        a.append(row(t, ac, vk, date(2026, 10, 1), "DEVIR-2026", debit=rnd.randrange(500000, 6000000),
                     opening="Evet", desc="Devir"))
        total = 0
        for _ in range(rnd.randint(4, 7)):
            counter += 1
            amount = rnd.randrange(125000, 9500000)
            total += amount
            a.append(row(t, ac, vk, date(2026, 10, rnd.randint(1, 28)), f"FTR-2026-{counter:06d}", debit=amount,
                         desc="Satış faturası"))
        for k in range(rnd.randint(1, 2)):
            counter += 1
            a.append(row(t, ac, vk, date(2026, 10, rnd.randint(5, 28)), f"TAH-2026-{counter:05d}",
                         credit=int(total * rnd.uniform(.2, .5)) // 100 * 100, desc="Tahsilat"))
    b = [dict(r) for r in a]
    truth = []

    def first(rows, p, prefix):
        return next(r for r in rows if r["account"] == p["account"] and r["doc"].startswith(prefix))

    def note(p, kind, doc, a_amt, b_amt, text):
        truth.append({"cari_kod": p["account"], "unvan": p["title"], "fark_turu": kind, "belge": doc,
                      "a_tutar": tl(a_amt) if a_amt is not None else "", "b_tutar": tl(b_amt) if b_amt is not None else "",
                      "aciklama": text})

    P = {p["n"]: p for p in parties}
    # 1) Yalnız A'da olan fatura
    r = first(b, P[3], "FTR"); b.remove(r)
    note(P[3], "yalniz_A", r["doc"], r["debit"], None, "Fatura karşı kaynakta yok")
    # 2) Yalnız B'de olan tahsilat
    b.append(row(P[5]["title"], P[5]["account"], P[5]["vkn"], date(2026, 10, 20), "TAH-2026-09005", credit=1250000,
                 desc="Tahsilat"))
    note(P[5], "yalniz_B", "TAH-2026-09005", None, 1250000, "Tahsilat yalnız ikinci kaynakta")
    # 3) Rakam yer değiştirme (fark 9'a bölünür)
    ra, rb = first(a, P[7], "FTR"), first(b, P[7], "FTR")
    ra["debit"], rb["debit"] = 1845000, 1854000
    note(P[7], "rakam_yer_degistirme", ra["doc"], 1845000, 1854000, "18.450,00 / 18.540,00: iki basamak yer değiştirmiş")
    # 4) Mükerrer kayıt (A'da)
    ra = first(a, P[9], "FTR"); a.append(dict(ra))
    note(P[9], "mukerrer", ra["doc"], ra["debit"] * 2, ra["debit"], "Aynı belge A'da iki kez")
    # 5) Ters işaret (B'de alacak yazılmış)
    rb = first(b, P[11], "FTR"); amount = rb["debit"]; rb["debit"], rb["credit"] = 0, amount
    note(P[11], "ters_isaret", rb["doc"], amount, -amount, "B'de borç yerine alacak")
    # 6) Dönem kayması
    a.append(row(P[13]["title"], P[13]["account"], P[13]["vkn"], date(2026, 10, 30), "FTR-2026-009013", debit=3180000,
                 desc="Satış faturası"))
    b.append(row(P[13]["title"], P[13]["account"], P[13]["vkn"], date(2026, 11, 2), "FTR-2026-009013", debit=3180000,
                 desc="Satış faturası"))
    note(P[13], "donem_kaymasi", "FTR-2026-009013", 3180000, 3180000, "A'da 30.10.2026, B'de 02.11.2026 kayıtlı")
    # 7) Para birimi etiketi farkı
    for r in b:
        if r["account"] == P[15]["account"]:
            r["cur"] = "EUR"
    note(P[15], "para_birimi", "", None, None, "Aynı cari B'de EUR etiketli; tutarlar aynı")
    # 8) İade çifti (net sıfır ama satır farkı)
    for doc, d, deb, cre, desc in (("FTR-2026-009017", date(2026, 10, 12), 2200000, 0, "Satış faturası"),
                                   ("IAD-2026-0017", date(2026, 10, 14), 0, 2200000, "İade")):
        a.append(row(P[17]["title"], P[17]["account"], P[17]["vkn"], d, doc, debit=deb, credit=cre, desc=desc))
    note(P[17], "iade_cifti", "FTR-2026-009017 / IAD-2026-0017", 0, None, "Fatura ve iadesi yalnız A'da; net etki sıfır")
    # 9) Belge numarası biçim farkı
    for r in b:
        if r["account"] == P[19]["account"] and r["doc"].startswith("FTR"):
            r["doc"] = r["doc"].replace("-", "")
    note(P[19], "belge_no_bicimi", "FTR-2026-…", None, None, "B'de tirelersiz yazılmış; tutarlar aynı")
    # 10) Açıklanamayan
    a.append(row(P[21]["title"], P[21]["account"], P[21]["vkn"], date(2026, 10, 27), "DUZ-2026-0021", debit=41735,
                 desc="Cari düzeltme"))
    note(P[21], "aciklanamayan", "DUZ-2026-0021", 41735, None, "Karşılığı olmayan düzeltme satırı")
    # 11) İki satırlık kombinasyon
    for doc, amt in (("TAH-2026-09023", 110000), ("TAH-2026-09024", 34550)):
        b.append(row(P[23]["title"], P[23]["account"], P[23]["vkn"], date(2026, 10, 22), doc, credit=amt,
                     desc="Tahsilat"))
    note(P[23], "kombinasyon", "TAH-2026-09023 + TAH-2026-09024", None, 144550, "İki B-only tahsilat farkın tamamını açıklıyor")
    # Karşı taraf unvan gürültüsü
    for r in b:
        k = rnd.random()
        r["title"] = r["title"].upper() if k < .15 else f"  {r['title']}  " if k < .25 else r["title"]
    rnd.shuffle(b)
    return a, b, truth


def net_by_account(rows):
    out = defaultdict(int)
    for r in rows:
        if r["opening"] == "Evet" or not PERIOD[0] <= r["date"] <= PERIOD[1]:
            continue
        out[(r["account"], r["cur"])] += r["debit"] - r["credit"]
    return out


def write(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([r["title"], r["account"], r["vkn"], COMPANY, r["date"].strftime("%d.%m.%Y"), r["doc"],
                        tl(r["debit"]), tl(r["credit"]), r["cur"], "İşlendi", r["opening"], r["desc"]])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    a, b, truth = build(args.seed)
    write(args.out / "ANONIM-kaynak-A.csv", a)
    write(args.out / "ANONIM-kaynak-B.csv", b)
    with open(args.out / "ANONIM-enjekte-edilen-farklar.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(truth[0]), delimiter=";")
        w.writeheader(); w.writerows(truth)
    na, nb = net_by_account(a), net_by_account(b)
    with open(args.out / "ANONIM-beklenen-cari-farklari.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Cari kod", "Para birimi (A)", "A net (Ekim)", "B net (Ekim)", "Fark (A − B)"])
        for (acc, cur) in sorted(set(na) | set(nb)):
            va, vb = na.get((acc, cur)), nb.get((acc, cur))
            w.writerow([acc, cur, tl(va) if va is not None else "", tl(vb) if vb is not None else "",
                        tl(va - vb) if va is not None and vb is not None else "karşılaştırılamaz"])
    print(f"A: {len(a)} satır, B: {len(b)} satır, enjekte edilen fark: {len(truth)}")


if __name__ == "__main__":
    main()
