# Jüri gözüyle değerlendirme

Kuluçka jürisi bu projeye üç soru soracaktır: **Gerçek bir acı var mı? Bu çözüm onu çözüyor mu? Sohbet botuna sorsam aynısını alamaz mıydım?** Aşağıda önce eleştiriler, sonra bu turda yapılan düzeltmeler, en sonda hâlâ açık olanlar var.

## 1. Eleştiriler

| # | Eleştiri | Ağırlık |
| --- | --- | --- |
| 1 | **Tek bir problem yok.** Belge arşivi, fiş takibi, yönlendirme, mutabakat, hizmet gideri ve iade aynı uygulamada. Yedi modül, yedi ayrı ürün gibi. Jüri “ne işe yarıyor?” sorusuna tek cümlelik yanıt alamıyor. | Kritik |
| 2 | **Değer ölçülmüyor.** Uygulama kaç TL’lik sorunu bulduğunu, kaçının geri alındığını göstermiyordu. Sayaçlar yalnızca kayıt adedi veriyordu. Kuluçkada “etki” kanıtı bu olmadan eksik kalır. | Kritik |
| 3 | **README bir ürün tanıtımı değil, teknik şartname.** Probleme, kullanıcıya ve farka değil, düğmelere ve kısıtlara ayrılmış. 13 KB yoğun metin jüride okunmaz. | Yüksek |
| 4 | **Sohbet botundan farkı anlatılmıyor.** Gerçek fark (deterministik kuruş hesabı, kalıcı kanıt zinciri, yerel veri) var ama hiçbir yerde söylenmiyordu. | Yüksek |
| 5 | **“Akıllı arama” gösteriş riski.** Arama sabit regex kurallarıyla “Mart KDV-2”, “bekleyen iadeler” gibi kalıpları filtreye çeviriyor. Serbest metin anlamıyor. Doğru dürüst (kapsamı gösteriyor) ama vitrinde öne çıkarılırsa abartı sayılır. | Orta |
| 5b | **Gerçek veri ve doğrulama yok.** Tüm örnekler kurgusal. Kullanıcı görüşmesi, pilot süresi, önce/sonra ölçümü yok. Bu, ürünün zayıf değil, **henüz kanıtlanmamış** olduğu anlamına gelir. | Yüksek |
| 6 | **Gerçek dünyada kırılacak noktalar.** Türkçe Excel’in varsayılan CSV kodlaması Windows-1254 ama uygulama yalnızca UTF-8 okuyordu. Excel’in yazdığı `0.30000000000000004` türü tutarlar “geçersiz” sayılıyordu. İlk gerçek dosyada hata verirdi. | Yüksek |
| 7 | **Veri kaybı riski.** Tüm finansal kayıtlar tek SQLite dosyasında, otomatik yedek yok. Yedek “uygulamayı durdurup elle kopyalayın” idi. | Yüksek |
| 8 | **Ölçeklenme.** Her istek (liste, durum) tek JSON satırının tamamını, içindeki base64 PDF’lerle birlikte çözüyor. Yüzlerce belgeden sonra yavaşlar. Pilot için yeterli, ürün için değil. | Orta (açık) |
| 9 | **Geliştirici makinesine bağımlılık.** `Baslat.cmd` içinde yazarın Codex çalışma zamanının sabit yolu vardı. Başka bilgisayarda ölü kod. | Orta |
| 10 | **Kod tekrarı ve ölü kod.** `service/importer.py` içinde `file_reader.py` ile aynı tarih, tutar ve dosya okuma kodu kopyalıydı. `service/domain.py` içinde kullanılmayan bir veritabanı fonksiyonu ve tekrarlanan `now()`. Kullanılmayan importlar. Hiçbir yerde kullanılmayan bir örnek dosya. | Orta |
| 11 | **Hata.** Kanıt dosyası indirilirken özgün adı kaybolup `kanit` adıyla iniyordu. | Düşük |
| 12 | **Arayüz karmaşık.** Menüde 9 giriş, çok sayıda onay kutusu. Günlük kullanıcı için ilk ekranda “bugün ne yapmalıyım” yerine kayıt sayıları var. | Orta (açık) |

## 2. Önceki geliştirme turu

**Ürün odağı ve ölçüm**
- Ana sayfaya **Etki özeti** eklendi ([desk_report.py](desk_report.py) `impact`, [web/desk.js](web/desk.js) `impactPanel`). Para birimi bazında: tespit edilen, henüz talep edilmemiş, talep edilen, kabul edilen, kabul edilmeyen, yanıt bekleyen, belgeyle gerçekleşen, kabul edilip gerçekleşmeyen tutar, tahsilat oranı ve açık muhasebe farkı. Süreç göstergeleri: hedef tarihi geçmiş iş, açık evrak sayısı ve ortalama bekleme, sonraki veriyle doğrulanan düzeltme. Örnek veride 140,00 TRY tespit, bunun 20,00 TRY’si henüz talep edilmemiş, 40,00 TRY belgeyle tahsil edilmiş.
- Ana sayfaya **Bugün yapılacaklar · öncelik sırasıyla** kuyruğu eklendi (`daily_actions`, `actionsPanel`): gecikmiş işler, henüz talep açılmamış kapanış sonrası ücretler (doğrudan tek tıkla "Talep aç" butonuyla) ve 7 gün içinde vadesi dolacak işler öncelik rozetleriyle sıralanıyor.
- Sol menü sadeleştirilip odaklı hale getirildi ([web/index.html](web/index.html)): **Sızıntı ve mutabakat** (Hizmet giderleri, İade ve düzeltmeler, Muhasebe kontrolleri) ana akış olarak üste alındı; belge arşivi, fiş, eksik evrak ve yönlendirme **Destek ve arşiv** altına gruplandı.
- README yeniden yazıldı: problem, tek döngü, sohbet botundan fark, 3 dakikalık gösterim, dürüst sınırlar. Eski ayrıntılar [docs/KULLANIM-REHBERI.md](docs/KULLANIM-REHBERI.md) içine taşındı, “serbest arama” iddiası “sabit kurallı filtre” olarak düzeltildi.

**Gerçek dosyada çalışma ve ilk gün sürtünmesi**
- Windows-1254 CSV (Türkçe Excel varsayılanı) okunuyor ([file_reader.py](file_reader.py)).
- Excel kuruş gürültüsü yuvarlanıyor, gerçek üçüncü ondalık hâlâ reddediliyor.
- Yaygın Türkçe ERP ve operatör sütun başlıkları (VKN, Cari Unvanı, Hat No, İptal Tarihi, Fatura Tutarı vb.) için otomatik sütun başlığı önerisi eklendi ([web/ui.js](web/ui.js), [web/desk.js](web/desk.js)).

**Güvenilirlik**
- Uygulama açılışında, veri değiştiyse `data/yedekler/` altına tutarlı kopya alınıyor, son 7 kopya saklanıyor ([storage.py](storage.py) `backup_database`).
- Kanıt dosyası özgün adıyla iniyor. Sorgu parametreli adreslerde `/api/config` ve `/api/state` doğru eşleniyor.

**Silinenler ve sadeleştirmeler**
- `service/importer.py`: kopya `normalized`, `day`, `money`, `read_file`, `fingerprint` silindi (yaklaşık 90 satır), tek kaynak `file_reader.py`.
- `service/domain.py`: kullanılmayan `database()`, tekrar eden `now()` ve 4 importu silindi.
- `web/ui.js`: `strings` ile birebir kopya olan `stringsForControl` silindi.
- `Baslat.cmd`: makineye özel Codex çalışma zamanı dalı silindi.
- Kullanılmayan importlar temizlendi (`workspace.py`, `tracking.py`, `test_desk.py`, `service/api.py` `__all__`).
- Hiçbir yerde kullanılmayan `examples/ORNEK-sonraki-donem.csv` silindi.

**Test:** `test_unit.py` eklendi (sunucusuz: tutar, kodlama, yedek, etki ve öncelikli aksiyon kuyruğu). `test_workflow.py` ve `test_desk.py` kanıt adı ve etki alanıyla genişletildi. Toplam 12 test geçiyor.

> [!NOTE]
> Arayüz değişiklikleri API ve birim/kabul testleriyle doğrulandı; tarayıcı otomasyonu bu oturumda bağlı olmadığı için ilk açılışta `Baslat.cmd` ile ana sayfadaki Etki özeti ve Bugün yapılacaklar panelini bir kez gözle kontrol edin.

## 3. Hâlâ açık olanlar (öncelik sırasıyla)

1. **Gerçek pilot ve ölçüm.** Bir kurumdan anonim iki aylık veriyle çalışın. Ölçün: dosya hazırlama süresi (önce/sonra), bulunan ve geri alınan TL, yanlış alarm oranı. Etki özeti bu sayıların kaynağıdır. Kurgusal sayıyı gerçekmiş gibi sunmayın.
2. **Kullanıcı görüşmeleri.** En az 5 muhasebe/finans çalışanıyla “bu ücreti en son ne zaman fark ettiniz, nasıl takip ediyorsunuz” görüşmesi. Jüri talep kanıtı ister.
3. **Veri katmanı.** Dosyaları (PDF, kaynak) ayrı tabloya ve kayıtları ilişkisel şemaya taşıyın. Çok kullanıcılı yetki ve şifreleme bunun ardından gelir.
4. **ERP dışa aktarım profilleri.** Logo, Mikro ve PaperWork’ün gerçek dışa aktarım örnekleri geldiğinde tek tıkla yüklenen hazır şablonlar ekleyin.

## 4. Jüri soruları ve önerilen yanıtlar

- **“Bunu ChatGPT’ye dosya yükleyip yaptıramaz mıyım?”** Bir sohbet aracı iki dosyayı karşılaştırabilir. Bu ürün her ay aynı muhasebe kurallarını çalıştırır. Kuruş sonuçlarını özgün satırlara bağlar, talep ve belge tarihçesini yerel veritabanında saklar ve dışa aktarılabilen kanıt paketi üretir. Jüri bunu Ekim ve Kasım dosyalarıyla aynı oturumda görebilir.
- **“Müşteri kim, kim öder?”** Henüz kanıtlanmadı. Pilot sonrası “geri alınan tutarın yüzdesi” veya sabit aylık ücret modeli denenebilir. Bu varsayımdır, görüşmelerle sınanmalı.
- **“Veri güvenliği?”** Veri makineden çıkmaz, dış servis yok. Şifreleme ve yetkilendirme yok, açıkça sınır olarak yazılı.
- **“Hata yaparsa?”** Belirsiz durumda hüküm vermez (farklı para birimi, benzer unvan, eksik kapsam). Kullanıcıya bırakır ve nedenini yazar.
- **“Ölçeklenir mi?”** Pilot ölçeğinde evet. Sınır bilinen ve yazılı (bölüm 3, madde 4).

## 5. Pilot ölçüm protokolü

| Gösterge | Nasıl ölçülür |
| --- | --- |
| Hazırlama süresi | Aynı mutabakat/ücret kontrolü için mevcut yöntem ve uygulama süresi, 3 ay boyunca kronometre |
| Bulunan tutar | Etki özeti: Tespit edilen |
| Geri alınan tutar | Etki özeti: Belgeyle doğrulanan tahsil/düşüm |
| Yanlış alarm | Bulgulardan “geçerli ücret / sorun yok” diye kapatılanların oranı |
| Evrak bekleme süresi | Etki özeti: açık evrakta ortalama bekleme |
| Doğrulanan düzeltme | Etki özeti: sonraki veriyle doğrulanan düzeltme |

## 6. Jüri sürümü · 28 Kasım 2026

**Önerilen vitrin akışı:** Kapanıştan sonra aynı abonelikte iki farklı ayda görülen ücreti açın, son satırı önceki talebin tarihiyle karşılaştırın ve ilgili iadenin kanıt paketini gösterin. İşlem arşivi ve genel mutabakat bu tanıtımı destekleyen ayrı iş akışlarıdır.

### Uygulanan özellikler

- **Aylık tekrar izi.** Abonelik, teyitli kapanış tarihi ve para birimi aynı olan ve hizmet dönemi tek takvim ayı içinde kalan ücretleri gruplar. İki gözlenen ay gerekir. Belirsiz tutarlar, kıst dönemler ve geçerli ücret olarak kapatılan satırlar gruba alınmaz. Aylar, tutarlar, fatura referansı ve özgün dosya satırı listelenir. Talep sonrası faturalama belirteci tarih karşılaştırmasına dayanır.
- **Kanıt paketi.** Hizmet bulgusundan, mutabakat kaydından veya iadeden özet, satır düzeyi JSON, karar geçmişi ve SHA-256 kontrol listesi çıkar. Aynı kapsamda doğrulanmış bir mutabakat düzeltmesi varsa sonraki çalıştırma ve satırları da pakete girer. Özgün dosyalar açık seçimle eklenir. Özgün içerik bulunamaz veya hash uyuşmazsa paket bunu yazar. Hash listesi elektronik imza sağlamaz.
- **Eşleştirilmiş süre ölçümü.** Aynı iş ve dönem için mevcut yöntem ve uygulama süreleri saniye cinsinden kaydedilir. Kapsam onayı ve ölçüm açıklaması gerekir. Yinelenen karşılaştırmalar reddedilir. Kazanç ve kayıp net farkta korunur. Gerçek ölçüm girilmediyse sonuç üretilmez.
- **İnsan kararı ve finansal ayrım.** Geçerli ücret kararı gerekçesiyle saklanır ve açık aday tutarından düşer. Belirsiz tutara bağlı iade talebi açılmaz. Belgeye dayalı nakit iade ve faturadan düşüm, iade faturasından ayrı ölçülür. Yeni mutabakat döneminin gelmesi eski açık dönemi otomatik temizlemez.

**Kurgusal gösterim sonucu:** 005001 aboneliğinde Ekim 140,00 TRY, Kasım 125,00 TRY. Toplam 265,00 TRY incelemeye konu. 120,00 TRY tutarlı talebin 100,00 TRY’si kabul edilmiş, 40,00 TRY nakit iade edilmiş ve 60,00 TRY kabul edilmiş bakiye açık. Kasım faturası ilk talep tarihinden sonra kesilmiş. Bu sayılar müşteri sonucu değildir. Demo süre verisi içermez.

### Doğrulama

- 12 başlangıç testi ve son durumda 23 unittest testi geçti. Son kontrolde proje Python dosyalarında pyflakes 0 uyarı verdi. İki arayüz betiği sözdizimi denetiminden geçti.
- Tarayıcıda ana sayfa düzeni, iki ayın açılması, Kasım kaynak satırı, kanıt paketi paneli ve ölçüm kapsamı onayı denendi. ZIP içeriği ve SHA-256 listesi otomatik testte ve üretilen kurgusal dosyada doğrulandı.

### Değişiklik listesi

| Tür | Dosya | Değişiklik ve nedeni |
| --- | --- | --- |
| Yeni | pilot.py | Tekrar tespiti, eşleştirilmiş süre ölçümü ve kaynaklarıyla doğrulanabilir kanıt ZIP’i. |
| Yeni | test_pilot.py | Aylar arası tekrar, belirsizlik, karar, süre, tahsilat, yedek ve mutabakat düzeltme kanıtı testleri. |
| Yeni | requirements-dev.txt | pyflakes kurulumunun tekrarlanabilmesi. |
| Yeni | examples/ORNEK-ucretler-kasim.csv | Aynı aboneliğe ilk talepten sonra kesilmiş kurgusal Kasım satırı. |
| Yeni | data/juri-demo.sqlite3 | Önceki çalışma alanlarından bağımsız kurgusal demo. |
| Yeni | data/yedekler/juri-demo-20261128-205251-130226.sqlite3 | Demo başlatılırken üretilen tutarlı yerel yedek. |
| Yeni | ornek-raporlar/ORNEK-Juri-Kanit-Paketi.zip | Kurgusal iadeden üretilmiş, SHA-256 listesi doğrulanmış kanıt örneği. |
| Değişti | app.py | İnceleme, ölçüm ve ZIP uç noktalarının yerel uygulamaya bağlanması. |
| Değişti | Baslat.cmd | 8774 üzerinde ayrı **3 · jüri demosu** seçeneği. |
| Değişti | desk_report.py | Etki göstergelerinin ayrılması, yeni dönemle kaybolan açık farkların korunması, gerekçeli kararın ve tekrarın görünmesi. |
| Değişti | file_reader.py | Türkçe CSV ayracının seçilen başlıktan ve alıntılanmış hücreler dikkate alınarak belirlenmesi. |
| Değişti | seed_demo.py | Kasım tekrarı ve geçmiş talep tarihinin kurgusal senaryoya eklenmesi. |
| Değişti | service/api.py | Gerekçeli hizmet inceleme kararının kaydedilmesi. |
| Değişti | service/domain.py | Kullanılmayan eski paralel iade güncellemesinin ve artık kullanılmayan hesap alanlarının kaldırılması. Geçmişte saklanan takip verisi korunur. |
| Değişti | storage.py | Geçici SQLite kopyasının bütünlüğünü denetleyip yedeği tek adımda yayımlama. |
| Değişti | workspace.py | Süre kayıtlarının yerel saklanması ve belirsiz/geçerli ücret bulgusuna talep bağlama engeli. |
| Değişti | web/desk.js | Öncelik listesi, etki, aylık kanıt, süre ve ZIP panelleri. Kullanılmayan activateForm kaldırıldı. |
| Değişti | web/ui.js | Mutabakat ayrıntısına kanıt paketi girişi. |
| Değişti | web/index.html | Güncel stiller ve betikler için varlık sürümü. |
| Değişti | web/style.css | Sade öncelik listesi ve responsive ana ekran yerleşimi. |
| Değişti | test_desk.py | Yeni uç noktaların ve inceleme kararının rapor davranışının doğrulanması. |
| Değişti | test_unit.py | Seçili CSV başlığı ve iki aylık demo toplamları için doğrulama. |
| Değişti | README.md | Odak, gerçek kullanım, jüri başlangıcı ve gösterim akışı. |
| Değişti | docs/KULLANIM-REHBERI.md | Hesap kuralları, ölçüm, kanıt dışa aktarımı ve örnek beklentiler. |
| Değişti | JURI-DEGERLENDIRMESI.md | Karar gerekçeleri, doğrulama ve saha planı. |

Dosya silinmedi. Kod temizliği değişen dosyaların içinde yapıldı.

### Gerçek saha doğrulaması

1. Anonimleştirilmiş kapanış teyitleri, en az üç aylık operatör faturası ve iade belgeleriyle bire bir geri izleme oturumu yapın. Aynı kapsamlı mutabakat verisini ayrı pilot serisinde sınayın.
2. Mevcut yöntem ile uygulamayı aynı görev, dosya kapsamı ve tamamlanma ölçütüyle süre tutarak karşılaştırın. Dönem ve ölçüm adımını kaydedin. Parasal iadeyi kabul edilen tutardan ve yalnızca düzenlenmiş iade faturasından ayırın.
3. İncelenen bulgular için karar oranını ve kullanıcı tarafından gerekçeyle geçerli sayılan ücretlerin payını ölçün. Eksik belgeli ve belirsiz kayıtları ayrı raporlayın.
4. Pilot verisine ilişkin erişim izinlerini, yedeklerin başka bir yetkili ortama alınmasını ve yük sınırını test edin. Tek kullanıcı ve şifrelenmemiş yerel SQLite sınırları devam ediyor. ERP/operatör entegrasyonuna geçmeden gerçek dışa aktarım şemaları gerekir.
