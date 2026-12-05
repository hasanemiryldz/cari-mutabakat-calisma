"""Bir bulgunun olası nedenleri: yalnız kayıtlı satırlardan hesaplanan, kanıtı gösterilen adaylar.

Yapay zekâ bu adayları yalnız eleyip açıklayabilir; yeni satır veya tutar ekleyemez.
"""
from control import MATCH, DIFF, ONLY_A, ONLY_B, SINGLE, value_for
from tracking import run_of

VAT = (20, 18, 10, 8, 1)
KINDS = {
    "tek_tarafli_belge": "Belge yalnız bir tarafta var",
    "tutar_farki": "Aynı belgede tutarlar farklı",
    "kdv_net_brut": "KDV'li / KDV'siz tutar farkı olabilir",
    "yinelenen_kayit": "Aynı belge bir tarafta birden çok kez kayıtlı",
    "belge_eksik": "Belge veya cari kimliği eksik, eşleştirilemedi",
    "tarih_kaymasi": "Başka bir dönemde ters yönlü aynı fark var",
}


def vat_rate(big, small):
    if not small or big <= small:
        return None
    for rate in VAT:
        if abs(small * (100 + rate) - big * 100) <= 100:
            return rate
    return None


def explain(state, body):
    run = run_of(state, body["run"])
    row = next((r for r in run["results"] if r["id"] == body["id"]), None)
    if not row or row["result"] in (MATCH, SINGLE):
        raise ValueError("Neden önerisi için bir fark bulgusu seçin.")
    sources = {r: state["sources"].get(run[r]) for r in ("a", "b") if run[r]}
    rows = {r: {x["number"]: x for x in s["rows"]} for r, s in sources.items()}

    def amount(role, numbers):
        total = 0
        for n in numbers:
            item = rows.get(role, {}).get(n)
            if item:
                total += value_for(item["values"], sources[role], run["spec"])
        return total

    def label(role, numbers, fallback):
        for n in numbers:
            item = rows.get(role, {}).get(n)
            if item:
                v = item["values"]
                return v.get("document") or v.get("voucher") or fallback
        return fallback

    delta = (row["a"] or 0) - (row["b"] or 0)
    found, explained = [], 0
    for link in run["links"].get(row["id"], []):
        if link["result"] == MATCH:
            continue
        a_rows, b_rows = link["a"], link["b"]
        name = label("a", a_rows, label("b", b_rows, link["document"]))
        mine, theirs = amount("a", a_rows), amount("b", b_rows)
        part = mine - theirs
        item = {"belge": name, "a": a_rows, "b": b_rows, "tutar": part, "kapsam": "kismen", "guven": "yuksek"}
        if len(a_rows) > 1 or len(b_rows) > 1:
            item.update(tur="yinelenen_kayit", guven="orta", aciklama="Aynı belge anahtarıyla birden çok satır var; yinelenen veya bölünmüş kayıt olabilir.")
        elif link["result"] == ONLY_A or (a_rows and not b_rows):
            item.update(tur="tek_tarafli_belge", aciklama="Belge yalnız A kaynağında; karşı tarafta kaydı görünmüyor.")
        elif link["result"] == ONLY_B or (b_rows and not a_rows):
            item.update(tur="tek_tarafli_belge", aciklama="Belge yalnız B kaynağında; A tarafında kaydı görünmüyor.")
        elif link["result"] == DIFF:
            big, small = (mine, theirs) if abs(mine) >= abs(theirs) else (theirs, mine)
            rate = vat_rate(abs(big), abs(small))
            if rate:
                item.update(tur="kdv_net_brut", guven="orta", aciklama=f"Büyük tutar küçüğün %{rate} KDV'li hâline uyuyor; bir taraf net, diğeri brüt girmiş olabilir.")
            else:
                item.update(tur="tutar_farki", aciklama="Aynı belgede iki kaynakta farklı tutar var.")
        else:
            item.update(tur="belge_eksik", guven="dusuk", aciklama="Belge veya cari kimliği eksik olduğu için satırlar eşleştirilemedi.")
            item["tutar"] = None
        if item["tutar"] is not None:
            explained += part
            if part == delta:
                item["kapsam"] = "tamamini"
        found.append(item)
    for other in run["results"]:
        if (other["id"] != row["id"] and other["token"] == row["token"] and other["currency"] == row["currency"]
                and other["delta"] is not None and delta and other["delta"] == -delta and other["result"] != MATCH):
            found.append({"belge": "", "a": [], "b": [], "tutar": -other["delta"], "tur": "tarih_kaymasi", "guven": "orta",
                          "kapsam": "tamamini", "aciklama": f"{other['period']} döneminde aynı carinin aynı tutarlı ters yönlü farkı var; kayıt tarihi iki dönem arasında kaymış olabilir."})
    return {"aday": found, "delta": delta, "aciklanan": explained, "aciklanamayan": delta - explained,
            "turler": KINDS, "uyari": "Bunlar kayıtlardan çıkarılan olasılıklardır, kesin neden değildir."}
