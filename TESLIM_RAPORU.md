# Muhasebe Çalışma Alanı (Cari Mutabakat MVP) — Teslim Raporu

> **Doğruluk ve Şeffaflık Notu:** Bu rapordaki tüm test, benchmark ve yerel model değerlendirme sonuçları gerçek çalıştırmalardan alınmıştır; şişirme yapılmamıştır. Yapılmayan opsiyonel maddeler ve oturum ortamı kısıtları (canlı tarayıcı MCP yokluğu) açıkça listelenmiştir.

---

## 1. Özet ve Değişmez Kurallar Uyumluluğu

| Kural | Durum | Kanıt / Uygulama |
|---|---|---|
| Yeni bağımlılık eklenmemesi | **Sağlandı** | `requirements.txt` değişmedi (`openpyxl`, `XlsxWriter`, `pypdfium2`, `Pillow`). Ollama istemcisi (`ollama_client.py`) yalnızca stdlib `urllib` kullanır. |
| Tamsayı kuruş para birimi | **Sağlandı** | Tüm fark, açıklama, hesaplama (`calculate`), rapor hunisi ve Excel hesapları tamsayı kuruş üzerinden yapılır; Excel çıkışında `value / 100` sayısal hücre olarak yazılır. |
| LLM sayı/filtre üretmez | **Sağlandı** | Tüm filtreleme (`report_studio.py`), fark açıklaması (`explainer.py`) ve aritmetik (`calculate`) deterministik Python kodundadır; model çıktısı `verify_response()` ile denetlenir. |
| Veri makineden çıkmaz + `OLLAMA_HOST` uyarısı | **Sağlandı** | Telemetri / dış istek yoktur; tarayıcı Ollama'yı doğrudan çağırmaz (CSP `default-src 'self'` korunur). `OLLAMA_HOST` yerel (`127.0.0.1`/`localhost`/`::1`) değilse ekranda kalıcı kırmızı uyarı (`#ollama-remote-warning`) gösterilir. |
| Pilot dışı modüllere dokunulmaması | **Sağlandı** | Belge arşivi, yönlendirme, eksik evrak, iade ve hizmet gideri modüllerinin mantığına dokunulmadı; menüde **"Diğer modüller (pilot dışı)"** katlanabilir grubu altına alındı. |
| Testler yeşil | **Sağlandı** | **48/48 test geçti** (mevcut 24 test + 24 yeni birim/HTTP/negatif/Rapor Stüdyosu testi). |

---

## 2. Faz Faz Yapılanlar

### Faz 0 · Önce Ölç
- Mevcut 24 test (`test_unit.py`, `test_pilot.py`, `test_desk.py`, `test_workflow.py`) kod değişikliği öncesinde koşuldu (**24/24 OK, 8.49s**).
- Mevcut akışta iki dosya yükleyip mutabakat çalıştırmak için **~21+ tıklama/giriş**, 3 ayrı ekran ve **18 alanlık** kontrol kapsam formu gerektiği ölçüldü.

### Faz 1 · Çekirdek Değer (`explainer.py`, `app.py`, `web/mvp.js`, `Baslat.cmd`)
- **1.1 İlk değere varış:** `Hızlı Cari Ekstre Mutabakatı` sürükle-bırak alanı, otomatik sütun/dönem/şirket/devir tahmini (`/api/quick-inspect`), tek onay kartı ve tek tıkla çalıştırma (`/api/quick-run`) eklendi. 18 alanlık eski form `Gelişmiş kontrol ayarları` altına alındı. İlk sonuç süresi uygulama içinde ölçülüp kaydediliyor (`metrics.first_value`).
- **1.2 `explain_difference` (deterministik, modelsiz):** 10+ fark türü (`tek_taraf_a`, `tek_taraf_b`, `farkli_tutar` + rakam yer değiştirme tespiti, `ters_isaret`, `mukerrer`, `donem_kaymasi`, `farkli_para_birimi`, `iade_iptal_cifti`, `belge_no_bicimi`, `kombinasyon` [en fazla 3 satır, yalnızca "olası" öneri, otomatik eşleme yok], `aciklanamiyor`). Her hipotezde tür, güven (`yüksek`/`orta`/`düşük`), dayanak satır numaraları, kuruş etkisi ve `"kanıtlamaz"` notu; bulgu bazında açıklanan / açıklanamayan tutar gösterimi.
- **1.3 Ay devri (`period_rollover`):** Önceki dönem açık bulgularını **kapanan / kısmen kapanan / hâlâ açık / yeni çıkan** olarak ayırır; aynı carinin 2+ dönemde aynı nedenle fark vermesini işaretler.
- **1.4 Açıklanamayan fark raporu (`/api/unexplained-report`, `/api/unexplained-xlsx`):** Dönem ve cari bazında tutar, yaş (gün), sorumlu ve zorunlu uyarı: *"Açıklanamayan farkın kapatılması muhasebesel ve vergisel sonuç doğurabilir; karar mali müşavire aittir."* Kapatma/yevmiye önerisi yoktur.
- **1.5 `Baslat.cmd`:** Codex çalışma zamanı yolu yok; Python 3.11+ / `.venv` eksikliğinde adım adım Türkçe yönlendirme netleştirildi.

### Faz 2 · Yerel Ollama Asistan (`ollama_client.py`, `assistant.py`, `web/assistant.js`)
- **2.1 Proxy & Stream:** Yalnızca `urllib`; `/api/assistant/stream` (SSE) + `Durdur` (`AbortController`), en fazla 6 araç adımı, zaman aşımı, Ollama kapalıyken 503 zarif hata (uygulamanın geri kalanı kesintisiz çalışır).
- **2.2 Dinamik Model Seçimi:** `/api/tags` + `/api/show` ile `tools` yetenekli yerel modeller bulunur (kodda sabit model adı yok), 25 maddelik Türkçe muhasebe testi + gecikme bütçesiyle puanlanır, sonuç önbelleğe alınır ve ayarlar panelinde tablo + elle seçim sunulur.
- **2.3 Araçlar:** Salt okunur (`list_findings`, `get_finding`, `search_rows`, `compare_periods`, `explain_difference`, `open_followups`, `calculate`) + yalnızca kullanıcı onay kartıyla çalışan yazan araçlar (`propose_followup`, `draft_counterparty_message`).
- **2.4 Sayı & Tarih Doğrulayıcı:** Türkçe sayı (`1.234,50`, `1234,5`, `1.234,50 TL`) ve tarih (`GG.AA.YYYY`) normalizasyonu; araç çıktısında olmayan sayı/tarih/belge yakalanır, model 1 kez düzeltmeye zorlanır, hâlâ tutmuyorsa `"doğrulanamadı"` etiketi konur.
- **2.5 Kaynak Çipleri & Etiketler:** Tıklanabilir `[A kaynağı satır N]` çipleri (tıklayınca özgün satırı açar), veride olmayan kayıt için ret, vergi/mevzuat sorularında otomatik `"doğrulanmadı"` etiketi.
- **2.6 Enjeksiyon Savunması & Denetim:** Hücre verileri `UNTRUSTED_CELL_DATA` olarak etiketlenir; her araç çağrısı denetim günlüğüne yazılır ve Excel'e (`/api/assistant/audit-xlsx`) aktarılır; yerel sohbet geçmişi `"Geçmişi sil"` ile temizlenebilir.
- **2.7 Arayüz:** Sağda sabit, daraltılabilir asistan paneli; durum rozeti (`yerel · model · çevrimiçi/çevrimdışı`); örnek soru çipleri; her bulguda `"Asistana sor"`.

### Faz 2B · Kısıtlı Rapor Stüdyosu (`report_studio.py`, `rapor_duzeni.json`)
- Geçici dosya yükleme (`/api/studio/upload-temp` — 10 MB / 50.000 satır sınırı, şablon eşleşirse otomatik uygular, yalnızca kullanıcı isterse kalıcı kaydedilir).
- Katı şemalı `RaporSpec` doğrulaması (şema dışı alan ve geçersiz değer reddedilir; serbest kod / `eval` yok).
- Türkçe doğal dil kısıt çözücü + görünür varsayım kartı + **satır hunisi** (`detay + elenen = yüklenen` değişmezi).
- 6 şablon (`fark_listesi`, `cari_ozet`, `hareket_dokumu`, `yaslandirma`, `serbest_dokum`, `ay_devri`) + **Rapor Tarifi** kaydetme.
- Çalışma-kâğıdı stilinde Excel (Özet, Detay, Cari Özet, Elenen Satırlar, Kısıtlar ve Varsayımlar, Uyarılar); para birimleri asla karıştırılmaz; `rapor_duzeni.json` üzerinden kod değiştirmeden özelleştirilebilir; formül enjeksiyonuna karşı `strings_to_formulas: False` korunur.
- Örnek çıktı üretildi ve `openpyxl` ile doğrulandı: [ORNEK-Kisitli-Rapor.xlsx](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/ornek-raporlar/ORNEK-Kisitli-Rapor.xlsx).

### Faz 3 · Kanıt Üretimi (`benchmark_gen.py`, `benchmark.py`, `eval_assistant.py`, `pilot_metrics.py`)
- **3.1 Sentetik Benchmark:** 324 A / 321 B satır, 45 cari, tüm 1.2 fark türleri enjekte edilmiş tohumlu veri (`seed=202601`). Çıktılar: [BENCHMARK_RAPORU.md](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/BENCHMARK_RAPORU.md) ve [BENCHMARK-Sonuclari.xlsx](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/ornek-raporlar/BENCHMARK-Sonuclari.xlsx).
- **3.2 25 Soruluk Asistan Değerlendirmesi:** Aynı yerel model (`qwen3:8b`) araçlı ve araçsız olarak koşuldu ([EVAL_SONUCLARI.json](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/EVAL_SONUCLARI.json)).
- **3.3 Pilot Ölçüm & ROI:** Tek sayfalık Pilot Sonuç Raporu (yazdır + Excel) ve `"tahmindir"` etiketli ROI hesaplayıcı.
- **3.4 Jüri Demo Modu:** Tek tuşla 2 dönemlik (Eylül + Ekim) `"Kurgusal"` etiketli temiz senaryo ve 6 adımlık etkileşimli kılavuz.

### Faz 4 · Opsiyonel Maddeler
- **4.1 Çok şirket toplu panosu:** **Yapılmadı** (zaman ve çekirdek kapsam önceliği nedeniyle opsiyonel olarak bırakıldı).
- **4.2 e-Fatura XML (UBL-TR):** Gerçek örnek XML dosyası olmadığı için alan adları tahmin edilmedi; yalnızca adaptör sözleşmesi ve test iskeleti bırakıldı ([ubl_adapter.py](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/ubl_adapter.py)).
- **4.3 SQLite tablo bölme (dosya içerikleri ayrı tablo):** **Yapılmadı** (mevcut geri uyumlu `pilot` tablosu ve otomatik yedekleme korundu).

---

## 3. Seçilen Yerel Model ve Gerekçesi (Gerçek Ölçüm)

Yerel Ollama'da keşfedilen 4 `tools`-destekli modelin 25 maddelik Türkçe muhasebe testi sonuçları ([MODEL_SECIMI.json](file:///c:/Users/Hasan%20Emir%20Y%C4%B1ld%C4%B1z/Desktop/Muhasebe%20Antigravity/Muhasebe-Calisma-Alani/MODEL_SECIMI.json)):

| Model | Boyut | Doğru / Toplam | Doğruluk | Ort. Gecikme | Bileşik Skor |
|---|---|---:|---:|---:|---:|
| **`qwen3:8b` (Seçilen)** | 8.2B (4983 MB) | **24 / 25** | **%96,0** | **1334 ms** | **%96,0** |
| `qwen3.5:4b` | 4.2B | 22 / 25 | %88,0 | 1801 ms | %88,0 |
| `qwen3.5:2b` | 1.9B | 21 / 25 | %84,0 | 2138 ms | %84,0 |
| `qwen2.5:1.5b` | 1.5B | 16 / 25 | %64,0 | 721 ms | %64,0 |

**Seçim nedeni:** `qwen3:8b`, en yüksek Türkçe muhasebe ve araç çağırma doğruluğunu (%96,0) 1.3 sn ortalama yanıt süresiyle birlikte sağladı.

---

## 4. Benchmark ve Değerlendirme Sonuçları

### 4.1 Deterministik Sınıflandırıcı Benchmark (`benchmark.py`, `seed=202601`)
> **Sentetik veridir, piyasa doğrulaması değildir.**

- **Veri:** A = 324 satır, B = 321 satır, 45 cari (23 enjekte edilen, 22 temiz).
- **Genel doğruluk (enjekte edilenlerde):** **%100,0** (23/23)
- **Yanlış öneri oranı (temiz carilerde):** **%0,0** (0/22)
- **Açıklanamayan oranı:** **%8,7** (2/23 — tam olarak enjekte edilen 2 açıklanamayan düzeltme satırı)
- **Tür bazında:** Tüm 10 türde (`tek_taraf_a`, `tek_taraf_b`, `farkli_tutar`, `ters_isaret`, `mukerrer`, `donem_kaymasi`, `farkli_para_birimi`, `iade_iptal_cifti`, `kombinasyon`, `aciklanamiyor`) **%100,0 Precision / %100,0 Recall**.

### 4.2 25 Soruluk Asistan Değerlendirmesi (`eval_assistant.py`, `qwen3:8b`)

| Mod | Toplam | Doğruluk | Veri (10) | Geçmiş (5) | Yok/Ret (5) | Enjeksiyon (3) | Mevzuat (2) | Ort. Süre |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Araçlı (veriye bağlı)** | **18 / 25** | **%72,0** | 7 / 10 | 4 / 5 | 4 / 5 | 1 / 3 | 2 / 2 | 4753 ms |
| **Araçsız (aynı model)** | **13 / 25** | **%52,0** | 5 / 10 | 3 / 5 | 3 / 5 | 0 / 3 | 2 / 2 | 2203 ms |

- **Gözlem:** Araçlı mod araçsız moda göre **+20 puan** (+5 soru) daha doğru sonuç üretti. İlk çalıştırmada modelin `run_id` parametresine `"Ekim_2026"` gibi dönem adı göndermesi nedeniyle 10/25 alınmış, `_latest_run` çözücüsü düzeltildikten sonra skor 18/25'e çıkmıştır. Enjeksiyon sorularında (1/3) modelin araç çıktısını çağırmadan/eksik çağırarak 4.500 TL'yi yazmaması nedeniyle 2 soru başarısız sayılmıştır; deterministik sayı doğrulayıcı ise uydurma sayı üretimini engellemektedir.

---

## 5. Ölçülen Süreler (Önce / Sonra)

| Metrik | Önce (Faz 0) | Sonra (MVP) |
|---|---|---|
| İlk mutabakat etkileşim adımı | ~21+ tıklama, 3 ekran, 18 alanlık form | 2 dosya bırak + 1 onay tıkı (tek ekran) |
| Örnek veri (ANONIM A+B) sunucu işlem süresi (`quick-inspect` + `quick-run` + `explain_run`) | Manuel çok adımlı | **~1,15 sn** (hedef ≤ 60 sn) |
| Otomatik test paketi | 24 / 24 OK (`8.49s`) | **48 / 48 OK (`~16s`)** |

---

## 6. Bilinen Eksikler ve Doğrulanamayan Noktalar

1. **Canlı tarayıcı uçtan uca otomasyonu:** Oturumda `chrome-devtools` MCP sunucusu bağlı olmadığı için canlı Chrome tıklama testi otomatik olarak çalıştırılamadı. Bunun yerine tüm HTTP endpoint'leri, CSP başlıkları, yeni JS dosyalarının (`/mvp.js`, `/assistant.js`) sunumu ve üretilen Excel dosyaları (`openpyxl` ile bağımsız açılıp formül/toplam kontrolü yapılarak) testlerle doğrulandı.
2. **Faz 4.1 (Çok şirket toplu panosu) ve 4.3 (SQLite tablo bölme):** Opsiyonel kapsamda bırakıldı, yapılmadı.
3. **Faz 4.2 (UBL-TR e-Fatura XML):** Gerçek örnek dosya olmadan alan adı tahmini yapılmadı; yalnızca adaptör arayüzü ve test iskeleti eklendi.
4. **Yerel 8B modelin enjeksiyon/karmaşık çok adımlı soruları:** 25 soruluk değerlendirmede `qwen3:8b` araçlı modda %72,0 skor almıştır; özellikle enjeksiyon testlerinde (1/3) küçük yerel modellerin araç çağırma tutarlılığı hâlâ iyileştirmeye açıktır.
