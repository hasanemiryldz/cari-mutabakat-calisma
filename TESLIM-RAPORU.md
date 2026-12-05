# TESLİM RAPORU — Cari Ekstre Mutabakat Uygulaması (Mail + Prompt 2 Entegreli)

**Tarih:** 2026-12-05  
**Ortam:** Python 3.14.2 · Windows 11 (`10.0.26200`) · Intel64 Family 6 Model 183 Stepping 1  
**Bağımlılıklar:** `requirements.txt` değişmedi (`openpyxl`, `XlsxWriter`, `pypdfium2`, `Pillow` + Python stdlib).

---

## 1. Entegre Edilen Kapsam (Çekirdek S01–S16 + Prompt 1 & Prompt 2)

1. **Odak ve Menü (`app.py`, `web/index.html`):**
   - Belge arşivi, yönlendirme, iade, hizmet gideri ve genel sohbet asistanı varsayılan menüden çıkarıldı (`experimental_modules` bayrağı varsayılan kapalı, eski veriler korundu).
   - Ana döngü: **Kaynak yükle (veya ERP şablonu seç) → Kontrol → Taslak e-posta + Ek → Gönder → Yanıt → Yeni ekstreyle düzeltme doğrulandı → Kanıt paketi**.
2. **Prompt 1 — Mutabakat E-postası Motoru (`mailer.py`, `web/mail.js`, `test_mail.py`):**
   - Tüm tutar, bakiye ve belge satırları yalnızca deterministik `control.compare` sonucundan gelir (`{{alan}}` şablonları, yapay zekâ rakam üretimi yok).
   - `Eşleşti` ve `Tolerans içi` → *mutabıkız* (tolerans notuyla); `Tutar farkı`, `Yalnız A`, `Yalnız B` → *mutabık değiliz* (iki bakiye, fark ve farka neden olan belgeler); `Belirsiz`, `Kapsam`, `Veri kalitesi`, `Tek kaynak` → e-posta üretmez, nedenini gösterir.
   - Güvenli varsayılanlar: `test_mode=True`, `mode="review"`, `max_per_send=50`. SMTP ve IMAP şifreleri veritabanına, yedeğe veya günlüğe yazılmaz (`MUTABAKAT_SMTP_PASSWORD`, `MUTABAKAT_IMAP_PASSWORD` veya yalnızca süreç belleği).
   - SMTP ağ çağrısı SQLite yazma kilidinin dışında yapılır (`outgoing → deliver → record`); ortada kesilen gönderim `"Gönderiliyor"` kalır ve insan onayı olmadan tekrar gönderilmez.
3. **Prompt 2 — Girişim Ürünü Özellikleri (`mailer.py`, `erp_templates.py`, `test_prompt2.py`):**
   - **Yanıt Döngüsü (İmzalı Bağlantı & IMAP `In-Reply-To`):** HMAC-SHA256 imzalı hızlı yanıt bağlantısı (`hosted_reply_enabled` yerel sürümde varsayılan kapalı) + `imaplib` ile gelen kutusundan `In-Reply-To` / `References` eşleştirme (`poll_imap` / `ingest_raw_replies`). Gelen e-posta sınıflandırması (`Karşı taraf mutabık` / `Karşı taraf itiraz etti` / `Belirsiz`) **yalnızca öneri (`suggested_reply`)** olarak kaydedilir; insan onayı olmadan aktifleşmez ve **asla kendiliğinden bulgu kapatmaz**.
   - **Zamanlama ve Hatırlatma:** Yanıt süresi (`due_date`) geçen gönderimler için geciken iş listesi ve `[HATIRLATMA]` taslağı üretimi (`prepare_reminders`, enjekte edilebilir `as_of`).
   - **Ek Dosya:** `"Mutabık değiliz"` e-postalarına fark yaratan belgeleri içeren küçük **Excel (`.xlsx`)** ve **PDF (`.pdf`)** fark ekstresi otomatik eklenir (`attach_diff_files=True`).
   - **Kimlik ve Rehber:** Şirket + VKN / cari kod / anahtar yapısında çoklu yetkili (`contacts_list`), kişi başı onay durumu (`approved`) ve Türkçe / İngilizce (`tr` / `en`) şablon desteği.
   - **Normalize SQLite Tabloları:** `mail_contacts`, `mail_outbox` ve `mail_events` tabloları + JSON durumundan tablolara geçiş (`migrate_mail_to_sqlite_tables`).
   - **Denetim İzi ve Çift Göz Onayı:** `hazirlayan` ve `onaylayan` rolleri (`require_approver=True` iken hazırlayan kendi taslağını onaylayamaz), kaynak dosya SHA-256 özetleri (`source_digests`) ve e-posta metin özeti (`body_sha256`) hash zincirli `audit_log` içinde saklanır.
   - **ERP Giriş Şablonları (`erp_templates.py`, `examples/erp/`):** **Logo Tiger/GO**, **Mikro**, **Netsis**, **Zirve** ve **Paraşüt** cari ekstre dışa aktarım şablonları; **Logo, Mikro ve Netsis** için örnek dışa aktarım dosyalarıyla uçtan uca test edildi.
   - **Haftalık Pilot Ölçüm Raporu:** Gönderilen e-posta, yanıt oranı (`%`), ortalama yanıt süresi (saat), veride doğrulanan kapanış sayısı ve reddedilen eşleştirme sayısı doğrudan gerçek zaman damgalarından hesaplanır.
   - **KVKK ve Teslim Edilebilirlik Uyumu:** Kişisel veri saklama süresi (`retention_days`), KVKK silme işlemi (`mail-kvkk-erase`), erişim/silme günlüğü (`pii_access_log`) ve Ayarlar ekranında kurumsal **SPF / DKIM / DMARC** uyarısı.

---

## 2. Veri Koruma ve Geri Dönüş

- `data/yedekler/rollback-pre-focus-20261202-1627/` (ilk odak dönüşümü öncesi tam kopya)
- `data/yedekler/rollback-pre-mail-prompt2-20261205/` (Mail + Prompt 2 entegrasyonu öncesi tam dosya + SQLite `.backup()` kopyası)
- `data/yedekler/eski-veri-arsivi-20261202-1627.zip` (SHA-256 `manifest.json` doğrulamalı arşiv)

---

## 3. Gerçek SMTP Sağlayıcısıyla Elle Deneme Listesi

Canlı kurumsal SMTP sunucunuzla (ör. Microsoft 365, Google Workspace veya kurumsal posta sunucusu) üretime geçmeden önce şu 7 adımı sırayla doğrulayın:

1. Ortam değişkenini tanımlayın: `$env:MUTABAKAT_SMTP_PASSWORD = "<uygulama_sifresi>"` (veya ekran üzerinden yalnızca oturumluk girin).
2. `Mutabakat e-postası → Gönderim ayarları` bölümünde kurumsal SMTP sunucusu, port (`587` STARTTLS veya `465` SSL/TLS), gönderen adresi ve kendi adresinizi **Test alıcısı** olarak kaydedin (**Test modu açık** kalsın).
3. **Test e-postası gönder** butonuna basın; iletinin gelen kutusuna (spam'e düşmeden) ulaştığını ve posta başlığında `SPF=pass`, `DKIM=pass`, `DMARC=pass` göründüğünü kontrol edin.
4. Bir kontrol çalıştırması seçip **Taslakları hazırla** → **Bekleyen taslakları gönder** deyin; `[TEST]` önekli hem *mutabıkız* hem de `.xlsx` + `.pdf` ekli *mutabık değiliz* e-postalarının yalnız test alıcısına geldiğini ve bulgu takip durumunun değişmediğini doğrulayın.
5. `Ayarlar → JSON Yedek indir` ile yedek alıp açın; içinde SMTP/IMAP şifresinin yer almadığını doğrulayın.
6. İsteğe bağlı IMAP kullanıyorsanız `$env:MUTABAKAT_IMAP_PASSWORD` tanımlayıp test yanıtı gönderin; **IMAP gelen yanıtları eşleştir** butonunun yanıtı yalnızca *Öneri* olarak getirdiğini ve onayınız olmadan bulguyu kapatmadığını görün.
7. Tüm kontroller tamamlandığında **Test modu** kutusunu kapatıp gerçek gönderime geçin.

---

## 4. Doğrulananlar ve Yapılmayan / Kısmi Kalemler (Şeffaflık Notu)

- **Otomatik testlerle doğrulananlar:** Sahte SMTP sunucusu ile tüm Prompt 1 & Prompt 2 akışları (`test_mail.py`, `test_prompt2.py`), S01–S16 kabul senaryoları (`test_acceptance_s01_s16.py`) ve çekirdek test paketleri (**72 / 72 test**).
- **Doğrulanamayan / yerel ortam sınırı olanlar:**
  - Gerçek dış SMTP/IMAP sağlayıcısına (Gmail / M365) ağ üzerinden bağlanma denemesi yapılmadı (çevrimdışı / yerel güvenlik kuralı gereği yerel sahte SMTP ve RFC822/IMAP eşleştirme katmanıyla doğrulandı).
  - İmzalı tek-tık web yanıt sayfası barındırılan (public HTTPS) sunucu gerektirdiği için yerel sürümde güvenlik gereği varsayılan olarak kapalıdır (`hosted_reply_enabled=False`); uç noktası ve HMAC doğrulaması testlerle doğrulandı.
  - Logo, Mikro ve Netsis şablonları resmi dışa aktarım sütun adlarına uygun kurgusal CSV dosyalarıyla test edildi; canlı ticari ERP kurulumundan alınmış müşteri verisi kullanılmadı.
