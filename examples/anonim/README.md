# Anonim (kurgusal) örnek veri paketi

Tüm unvanlar, vergi numaraları ve belge numaraları uydurmadır. Gerçek veri değildir; piyasa doğrulaması sayılmaz.

| Dosya | Ne işe yarar |
| --- | --- |
| ANONIM-kaynak-A.csv / ANONIM-kaynak-B.csv | İki kaynak (A: bizim defter, B: ikinci kaynak). Uygulamadaki ORNEK-kaynak dosyalarıyla aynı sütunlar |
| ANONIM-enjekte-edilen-farklar.csv | Bilerek yerleştirilmiş 11 fark ve türü (doğru cevap anahtarı) |
| ANONIM-beklenen-cari-farklari.csv | Cari bazında beklenen Ekim farkı (devir hariç, B'deki Kasım satırı kapsam dışı) |
| anonim_veri_uretici.py | Aynı veriyi tohumla (seed) yeniden üretir: `python anonim_veri_uretici.py --seed 2026 --out .` |
| ORNEK-anonim-muhasebe-kontrolu-mevcut-uygulama.xlsx | Mevcut (değiştirilmemiş) uygulamanın bu veriden ürettiği Excel; hedef raporun başlangıç noktası |

Uygulamada kullanım: A'yı A rolüyle, B'yi B rolüyle içe aktarın (İşlem hareketleri, Borç/alacak net hareketi, Kayıt tarihi).
Kontrol: Şirket "Örnek Şirket", 01.10.2026–31.10.2026, iki kaynak kapsamı aynı, Cari kod, Borç − alacak, Devir kayıtlarını çıkar, tolerans 0.
