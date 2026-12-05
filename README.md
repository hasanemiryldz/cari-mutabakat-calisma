# Cari Ekstre Mutabakat Çalışma Alanı

Kullanıcının dışa aktardığı iki cari ekstreyi (`.xlsx` / `.csv`) karşılaştıran; farkları özgün kaynak satırlarıyla gösteren; onaylı cari eşleştirmelerini sürümlü olarak hatırlayan; açık farkları dönemler arasında izleyen ve düzeltme iddiasını yeni ekstreyle doğrulayan yerel, çevrimdışı çalışma aracı.

## Ürün Odak ve Kapsamı

- **Ana akış:** Dosyaları yükle → sütun ve kapsam önerisini incele → onayla → karşılaştır → farkın kanıtını aç → işlem/yanıt kaydet → yeni ekstreyle doğrula → kullanıcı kararıyla kapat veya açık tut.
- **Tamamen yerel:** Sunucu yalnızca `127.0.0.1` üzerinde çalışır; harici ağ, telemetri, LLM/asistan veya ERP bağlantısı yoktur.
- **Ana menü (5 ekran):**
  1. **Kontrol ve şablonlar:** Hızlı Cari Ekstre Mutabakatı (sürükle-bırak, A↔B yer değiştir, kapsam onayı, Jüri Demosu), 18 alanlık katlanabilir gelişmiş kapsam formu ve onaylı cari eşleştirmeleri.
  2. **Sonuçlar ve ay devri:** Para birimi bazlı özet (para birimleri karıştırılmaz), satır bazlı fark kanıtı, aşamalı eşleştirme kayıtları ve "Ne değişti?" görünümü.
  3. **Fark takibi ve karşı taraf:** Açık bulgu kuyruğu, kısa işlem notu, kanıt eki, hedef tarih ve gecikenler filtresi, karşı taraf paylaşım paketi (XLSX / yazdırılabilir HTML / `.eml`), "oluşturuldu" vs "gönderildi" ayrımı ve yanıt içe alma.
  4. **Kapanış özeti:** Mutabakat açısından hazır/hazır değil değerlendirmesi, engelleyiciler ve uyarılar ayrı, SHA-256 doğrulamalı ZIP kanıt paketi.
  5. **Ayarlar:** Kaydedilmiş şablonlar, onaylı eşleştirmeler, JSON / v2 yedekleme ve geri yükleme, kapsam önizlemeli çalışma dosyası silme ve işlem geçmişi.

## Kurulum ve Başlatma

Windows'ta tek tıkla:
```bat
Baslat.cmd
```

Veya komut satırından (`.venv` ile):
```powershell
.\.venv\Scripts\python.exe -B app.py --db data\mvp-live.sqlite3 --port 8770
```
Tarayıcıda `http://127.0.0.1:8770` adresini açın.

## Desteklenen Dosya Alanları ve Kurallar

- **Biçimler:** `.xlsx` ve UTF-8 / Windows-1254 `.csv` (en fazla 10 MB, 50.000 veri satırı, 150 sütun).
- **Para birimleri:** `TRY`, `USD`, `EUR` — `Decimal` ile çözümlenir, tam sayı kuruş/cent olarak saklanır. Para birimleri arasında toplama veya çevrim yapılmaz.
- **Belirsiz girdiler:** Açık sayı biçimi seçilmeden `"1.234"` veya açık tarih biçimi seçilmeden `"03/04/2026"` gibi belirsiz girdiler sessizce yorumlanmaz; inceleme kuyruğuna alınır.
- **Formüller:** Formüller çalıştırılmaz. Eşlenen sütunda önbellek değeri olmayan formül sorun olarak işaretlenir; eşlenmeyen sütundaki formül satırı reddetmez.
- **Toplam ve devir satırları:** `Toplam`, `Ara Toplam`, `Genel Toplam`, `Yekün` satırları ayrıca sayılır ve hareketlerle çift sayılmaz.

## Sınırlamalar

- Bu araç ERP, genel muhasebe, e-Fatura/GİB kontrolü, mevzuat uygunluğu veya belge arşivi değildir.
- Kapanış değerlendirmesi yalnızca **"Mutabakat açısından hazır / hazır değil"** bilgisini verir; resmî dönem kapanışı veya vergi beyannamesi onayı değildir.
- ZIP kanıt paketindeki SHA-256 özeti bütünlük kontrolüdür; hukuki imza veya değiştirilemezlik garantisi değildir (yerel veritabanını yöneten kişi tüm zinciri yeniden oluşturabilir).
- Çoklu satır (1-N / N-1) aday araması en fazla 3 satır ve en fazla 24 eşleşmemiş satırlık aday kümesiyle sınırlıdır (`Arama sınırlı` olarak bildirilir).

## Kurgusal Demo ve Testler

- **Kurgusal örnek dosyalar:** `examples/ORNEK-kaynak-A.csv`, `examples/ORNEK-kaynak-B.csv`, `examples/ORNEK-kaynak-B-duzeltilmis.csv`, `examples/anonim/`.
- **Demo yürüyüşü:** Uygulamayı açın → **Tek tuşla Jüri Demosu** → **Sonuçlar ve ay devri** ekranında bir bulguyu açın → **Onaylı cari eşleştirmeleri** veya **Karşı taraf paketi** üretin → **Fark takibi** ekranından düzeltme doğrulamasını çalıştırın → **Kapanış özeti** ekranından kanıt paketini indirin.
- **Otomatik kabul ve birim testleri:**
```powershell
.\.venv\Scripts\python.exe -m unittest test_acceptance_s01_s16.py test_fazA_wiring.py test_faz0_golden.py test_faz1_storage.py test_faz2_intake.py test_faz3_reasons.py test_faz4_resolver.py test_faz7_package.py test_faz8_closing.py test_workflow.py test_phase1.py test_unit.py -v
```

## Yedekleme ve Geri Dönüş

- **Geri dönüş kopyası:** `data/yedekler/rollback-pre-focus-20261202-1627/` (tüm proje dosyaları ve SQLite `.backup()` kopyaları).
- **Eski modül verileri arşivi:** `data/yedekler/eski-veri-arsivi-20261202-1627.zip` (SHA-256 `manifest.json` ile doğrulanmış).
- **Uygulama içi yedek:** `Ayarlar → JSON Yedek indir` / `Yedek dosyasından geri yükle`.
