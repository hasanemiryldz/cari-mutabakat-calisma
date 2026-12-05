# Kullanım rehberi ve hesaplama sınırları

Bu belge [README.md](../README.md) içindeki hızlı başlangıcın ayrıntılı devamıdır. Tüm örnekler kurgusaldır. Akro verileri ve sistemleri kullanılmadı.

## Çalışma alanı akışları

Sol menüde **İş modülleri** ve **Raporlama ve ayarlar** ayrı gruplardır. Fiş ve işlemler, eksik evrak, yönlendirme, iadeler, belgeler, muhasebe kontrolleri ve hizmet giderlerine kendi ekranlarından girilir. Rapor merkezi kayıtlı verileri filtreleme, inceleme ve dışa aktarma için ayrı bir giriş noktasıdır. İş ekranındaki **Bu modülün raporunu aç** kısayolu seçili filtreleri rapora taşır.

- **Genel bakış** önce **Etki özeti** panelini gösterir: bulunan, talep edilen, kabul edilen ve belgeyle gerçekleşen tutarlar para birimi bazında ayrı tutulur. Hemen altında açık işler, geçen hedef tarihler ve son dosyalar yer alır. **Mart KDV-2**, **Bu ay işlenen fişler**, **Mavi AŞ firmasının faturaları**, **Bekleyen iadeler** ve **Eksik belgeler** örnek aramalardır. Arama sabit kurallı bir filtre çevirisidir, serbest metin anlamaz. Yıl belirtilmediğinde ay adı tüm yılları kapsar.
- **Dosyalar ve belgeler** PDF’yi kayıt bilgileriyle arşivler. Dosyayı sayfa sayfa açın veya indirin, inceleme notu yazın ve işleme bağlayın. Arama PDF içeriği yerine kayıt bilgilerini kullanır. Excel ve CSV kaynakları bu bölümdeki ayrı akıştan eklenir.
- **İşlem ve evrak takibi** doğrudan kayıt veya Excel/CSV kaynağından işlem oluşturma sunar. Kaynak sistem durumu ve yerel takip ayrı alanlardır. Kurgusal **ÖRNEK-F-017** işleminde eksik mahsup belgesini kimden beklediğinizi görün. **ORNEK-Mahsup-Belgesi.pdf** dosyasını aynı şirket ve türle yükleyip talebe bağlayın. Kapatmadan önce belgeyi inceleyip gerekçeyi yazın. Talep metni kopyalanabilir.
- **Yönlendirme** sekmesinde şirket, birim ve işlem türüne göre doğrulanmış kural tanımlayın. Örnekteki fişin beklenen ve kaynakta görünen sorumluları farklıdır. Kural veya mevcut sorumlu eksikse hata ilan edilmez.
- **İade ve düzeltmeler** bir işlemi, muhasebe farkını veya hizmet gideri bulgusunu talebe bağlayabilir. Örnekte **120,00 TRY talep, 100,00 TRY kabul, 40,00 TRY nakit iade, 60,00 TRY kalan** vardır. İade faturası, faturadan düşüm ve nakit farklı sütunlardadır. Aynı belge veya şirket kapsamındaki aynı gerçekleşme referansı tekrar sayılmaz.
- **Muhasebe kontrolleri → Hizmet gideri kontrolü** kapanış ve ücret dosyalarını özgün satırlarıyla gösterir. 005001 aboneliğinin Ekim hizmet bedeli için 120,00 TRY tutarındaki bulgu ortak iade talebine bağlıdır. Kapanış kanıtı için arşivden PDF bağlanabilir. Kıst dönem ve cihaz taksiti manuel incelemeye kalır. Hizmet listesi ancak kapsamı doğrulandığında eşleşmeme kontrolü üretir.
- **Raporlar** günlük iş kayıtlarını, fişleri, evrakı, iadeleri, yönlendirmeyi, hizmet giderini ve belge envanterini filtreler. Ekran, Excel ve yazdırılabilir görünüm aynı rapor hesaplamasını kullanır.
- **Şablonlar ve ayarlar** kontrol şablonlarını, rapor ayarlarını ve yedeklemeyi açar. JSON yedeğinde kayıtlar ve özgün dosyalar bulunur. Geri yükleme seçili çalışma alanının yerini alır ve açık onay ister. Arayüzden en fazla 250 MB yedek yüklenebilir.

## Jüri demosu ve pilot ölçümü

**Baslat.cmd → 3** ayrı kurgusal jüri çalışma alanını açar. Eski örnek veya pilot veritabanına yükleme yapılmaz.

1. Genel bakışta **Bugün yapılacaklar** yeni talep ve vadeleri, **Etki özeti** parasal sonuçları gösterir. **Nakit iade ve faturadan düşüm** yalnız ilgili iki belge türünün toplamıdır. **Kabul edilen kalan**, talep kaydında kabul edilip gerçekleşme düşüldükten sonra açık kalan tutardır. İade faturası ve diğer belgeyle kaydedilen gerçekleşmeler ayrıntıda ayrı görünür.
2. **Farklı aylarda tekrar eden ücretler** aynı abonelik, teyitli kapanış ve para birimi için, kendi takvim ayı içinde kalan ve tutarı hesaplanabilen satırları izler. Farklı iki ay gerekir. Bir ay içindeki çoklu satırlar tutara girer fakat ay sayısını büyütmez. Eksik aylara tutar eklenmez. İlk talep ile karşılaştırmada fatura tarihi kullanılır. “Talep sonrası faturalandı” sistemin neden veya kusur hakkında hüküm verdiği anlamına gelmez.
3. Bir hizmet bulgusundan **İnceleme kararı kaydet** seçeneğiyle gerekçe girin. **Geçerli ücret** kararı açık kuyruktan ve aday tutardan çıkarılır, kaynak bilgisi geçmişte korunur. Belirsiz tutar veya bağlı talep durumunda bu akışın sınırları ekranda belirtilir.
4. Hizmet, mutabakat veya iade kaydından **Kanıt paketi** açılır. ZIP’te OZET.txt, satırlar ve ilişkiler için kanit.json, dosya bütünlüğü için SHA256SUMS.txt bulunur. Kuruş değerleri JSON’da tamsayıdır. İsterseniz özgün kaynak ve belgeleri de açıkça seçin. Özgün belgeler başka kayıtlar içerebilir. Paketin üst sınırı eklenen özgün dosyalarda 40 MB’tır. Kaynağı eksik veya parmak izi uyuşmayan dosya listede işaretlenir.
5. **Ölçümler** ekranında dönem, iş ve yöntem notuyla mevcut yöntem ve uygulama sürelerini saniye olarak kaydedin. İş, kaynak kapsamı ve ölçüm başlangıç/bitişi aynı olmalıdır. Aynı dönem ve iş yeniden sayılmaz. Toplam, kaydedilmiş farkların netidir. Uygulama daha yavaşsa sonuç negatif fark olarak hesaba girer. Demo süresi önceden doldurulmaz.

## İlk kontrol (mutabakat)

1. **Kaynaklar** alanında ORNEK-kaynak-A.csv dosyasını A rolüyle önizleyin. **İşlem hareketleri**, **Borç/alacak net hareketi** ve **Kayıt tarihi** seçili olsun. Satırları doğrulayıp **Kurgusal örnek veri** işaretli olarak kaydedin. ORNEK-kaynak-B.csv için B rolüyle tekrarlayın.
2. **Kontrol ve şablonlar** alanında şirketi **Örnek Şirket** girin. Kontrol dönemini ve iki kaynak kapsamını 01.10.2026–31.10.2026 seçin. **Ay bazında**, **Unvan**, **Borç − alacak**, **Devir kayıtlarını çıkar** ve sıfır tolerans kullanın. Kapsamı doğrulayıp kontrolü çalıştırın. Tek kaynak özeti için yalnız A dosyasını seçin.
3. **Sonuçlar ve takip** alanında bir satırı **İncele** ile açın. İki kaynağın özgün satırları ve uygulanabildiği yerde belge/fiş anahtarı sonuçları gösterilir. Açıklama, sorumlu, kapatma nedeni ve kanıt dosyası eklenebilir.
4. Kontrolü şablon olarak kaydedin. Sonraki ay önizlemede şablonu ve kaynak rolünü seçin. Eşleme ancak başlık satırı ve başlıklar aynıysa otomatik uygulanır. Değişmiş şemayı inceleyip açıkça onaylayın.
5. **Rapor ve Excel** alanında çalıştırmayı, filtreleri, pivot gruplarını ve sütunları seçin. Raporu oluşturup Excel’i indirin.

### Düzeltmeyi doğrulama

İlk çalıştırmada Mavi AŞ bulgusuna bir takip kaydı ekleyin ve düzeltme bildirimi kutusunu işaretleyin. ORNEK-kaynak-B-duzeltilmis.csv dosyasını B rolünde kaydedin. Aynı A kaynağı ve **aynı kontrol dönemi, kapsam ve kurallarla** yeni kontrol çalıştırın. İlk çalıştırmayı tekrar açıp Mavi AŞ bulgusuna yeni çalıştırmayı bağlayın. Uygulama, iki kaynakta aynı cari, dönem ve para birimi için fark tam sıfırsa ve en az bir kaynak güncellendiyse doğrulama kaydeder. Bu işlem, farkı kapatan muhasebe işleminin nedenini kendi başına belirlemez. İleri aya ait bir çalıştırma aynı kapsamlı doğrulama olarak kabul edilmez.

## Beklenen örnek sonuçlar

| Örnek | Beklenen |
| --- | --- |
| Mavi AŞ | Büyük/küçük harf ve boşluk farkları normalleşir. Devir hariç 900,00 / 850,00 TRY, fark +50,00 TRY |
| Mavi AŞ, vergi numarası ve cari kod gruplaması | 0001 ve 0002 ayrı kalır. 0002 hesabı 200,00 / 200,00 TRY ile eşleşir |
| Deniz Ltd | 300,00 / 350,00 TRY, fark −50,00 TRY |
| Kuzey Tekstil / Kuzey Tekstil Ltd | Unvan bazında olası eşleşme. Açıkça onaylanan eşleştirmeyle yeni çalıştırmada 50,00 / 50,00 TRY |
| Sarı Bakır / Mercan Tasarım | Ayrı tek kaynak bulguları. Tutar eşitliği eşleşme kanıtı sayılmaz |
| Sedir Ofis | EUR ve USD ayrı. Grup karşılaştırılamıyor |
| TRY karşılaştırılabilir toplam | Net fark 0,00. Pozitif ve negatif farklar +65,00 ve −65,00 TRY |
| B kapsamı 10.10.2026’da başlatılır | 01.10.2026–31.10.2026 kontrol kapsamı karşılanmaz |
| ORNEK-bakiye.csv | Başlık 2. satır. Biriken bakiye türünde son sıra seçilir. Mavi AŞ toplamı 910,00 TRY. Dönem sonu listesi türünde aynı tarihte yinelenen cari bakiye kalite sorunu oluşturur |
| ORNEK-sorunlu.csv | 6. satırda tarih ve borç eksik. Kısmi aktarım açık onay ister. Kontrol kesin fark üretmez |
| Aynı dosya ve eşleme | Yeni kaynak veya tekrar kontrol satırı oluşmaz |
| ORNEK-kaynak-B-duzeltilmis.csv | İlk Ekim kapsamıyla bağlanan sonraki kontrolde Mavi AŞ farkı doğrulanmış olarak kapanır |
| Jüri Etki özeti (TRY) | İncelemeye konu 265,00 · talep edilmemiş 145,00 · talep 120,00 · kabul 100,00 · belgeli nakit iade 40,00 · kalan 60,00 |
| Jüri tekrar görünümü | 005001 iki farklı ay. 140,00 TRY Ekim, 125,00 TRY Kasım. Kasım faturası ilk talepten sonra. |

## Destek ve hesaplama sınırları

- CSV UTF-8 veya Türkçe Windows (Windows-1254) kodlamasında, ayraç noktalı virgül, virgül veya sekme olabilir. Excel `.xlsx` desteklenir. En fazla 10 MB, 50.000 veri satırı ve 150 sütun. Formüllü satırları önce değer olarak kaydedin. Baştaki sıfırları metin ya da sabit sıfır dolgulu Excel biçimiyle saklayın. Kaynaktan önceden silinmiş sıfırlar geri getirilemez.
- Excel tarih hücresi, GG.AA.YYYY, GG/AA/YYYY ve YYYY-AA-GG desteklenir. Para hesapları tamsayı alt birimle yapılır. En fazla iki ondalık basamak desteklenir. Excel’in yazdığı kuruş gürültüsü (0,30000000000000004 gibi) yuvarlanır, gerçek üçüncü ondalık reddedilir. Excel çıktısında tutarlar sayı, tarihler tarih, kaynak metinleri güvenli metin hücreleridir.
- Hareketlerde borç ve alacak birlikte eşleştirilir veya doğrudan işlem tutarı seçilir. İşaret seçimi borç/alacak netine uygulanır. İşlem tutarı ve bakiye kaynak işaretini korur. Devir satırları hareket netine dahil edilebilir veya çıkarılabilir. Devir dahil hareket sonucu resmi dönem sonu bakiye listesiyle karşılaştırılmaz.
- Dönem sonu listesinde her cari için dönem bitişinde tek satır gerekir. Biriken bakiye, seçilen dönemin içindeki son hareketten alınır. Son gün birden çok kayıt varsa benzersiz sıra gerekir. Dönem öncesi bakiye otomatik taşınmaz.
- Vergi numarası altında birden fazla hesabı ayrı tutmak için vergi numarası ve cari kod birlikte gruplanabilir. Belge/fiş kontrolü iki kaynakta ortak belge/fiş kimliği, cari kimliği, tarih ve para birimini kullanır. Yinelenen veya eksik anahtarlar otomatik eşleşmez.
- Kaynak kapsamı kullanıcı beyanına dayanır. Kapsam veya veri türü farklıysa kesin fark üretilmez. Sorunlu satırların kapsam dışı olduğu belirlenemiyorsa kesin farklar askıya alınır.
- Tek kullanıcı için tasarlandı. Tüm kayıtlar tek bir SQLite satırında JSON olarak saklanır. Bu pilot ölçeği (birkaç yüz belge, on binlerce satır) için yeterlidir. Daha büyük hacim için ilişkisel şema gerekir. Veritabanı düzeyinde şifreleme yoktur. Kurumun klasör erişim politikası geçerlidir.
- Uygulama her açılışta, veritabanı değiştiyse `yedekler/` klasörüne tutarlı bir kopya alır ve son 7 kopyayı saklar. Bu kopyalar aynı diskte durur. Kalıcı yedek için klasörü kurumun yetkili deposuna ayrıca kopyalayın.

## Testler

Proje klasöründe geliştirme bağımlılıklarını yükleyin ve yalnız uygulama kodunu denetleyin.

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pyflakes (Get-ChildItem -File -Filter *.py).Name service
~~~

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -p "test_*.py" -v
~~~

- `test_unit.py`: sunucu gerektirmez. Tutar yuvarlama, Windows-1254 CSV, seçilen başlıktan ayraç algılama, otomatik yedek ve Etki özeti hesabı.
- `test_pilot.py`: aylar arası tekrar, gerekçeli inceleme, belirsiz ücret engeli, kanıt paketi, süre eşleştirmesi, tahsilat ayrımı ve bozuk yedek güvencesi.
- `test_workflow.py` ve `test_desk.py`: yerel HTTP üzerinden CSV/XLSX aktarımını, tekrar önlemeyi, bakiye sırasını, kapsam ve eşleştirmeyi, şablon tekrar kullanımını, KDV-2 aramasını, PDF saklama ve sayfa görüntüsünü, evrak kapatmayı, yönlendirme kararını, kısmi iadeyi, hizmet ve iade bağlantısını, yedek geri yüklemeyi, yeniden başlatma sonrası kalıcılığı ve filtreli XLSX’in bağımsız olarak tekrar açılmasını doğrular.

## Gerçek pilotta istenecek veriler

- Aynı şirket, dönem, hesap grubu ve para birimi için anonimleştirilmiş iki dışa aktarım ve bunların kapsamı.
- Cari kod, vergi numarası ve unvan ilişki kuralları. Belge/fiş numarasının benzersizlik düzeyi, kayıt ve belge tarihinin anlamı, gün içi hareket sırası ve bakiye işareti.
- Açılış/devir ayrımı, işlem durumları, vergi veya net/brüt kapsamı, kurumun tolerans kuralı ve karşılaştırılabilir kaynaklar.
- Kapatılmış vakalar, önceki ve güncel aynı kapsamlı dışa aktarımlar, açıklamalar ve kanıt referansları.
- Hizmet gideri için: abonelik kapanış listesi, kapanış belgeleri ve kapanıştan sonraki en az üç aylık fatura satırları.
- Pilot ölçümleri için dosya hazırlama, toplam kontrol ve sonuç inceleme süreleri, gereksiz uyarılar, açıklanabilen farklar, doğrulanan düzeltmeler ve sonraki ay şablon kurulum yükü.
