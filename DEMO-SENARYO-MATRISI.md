# Demo Senaryo Matrisi (KURGUSAL VERİ)

> **Uyarı:** Tüm VKN/TCKN numaraları KURGUSAL olarak üretilmiştir; rastlantıyla gerçek bir mükellefle çakışabilir.
- Şirket: `Demo Holding A.Ş. (KURGUSAL)` · Tohum: `202611` · UBL-TR XML: `30` adet

| ID | Alan | Senaryo | Beklenen Sonuç |
|---|---|---|---|
| `D01` | mutabakat | Tam eşleşen kontrol grubu (0001) | 0 bulgu |
| `D02` | mutabakat | Tek taraflı belge (0002) | tek_tarafli_belge (kanıtlı) |
| `D03` | mutabakat | Rakam yer değiştirme (0003) | tutar_farki (1234,50 vs 1243,50) |
| `D04` | mutabakat | Ters işaret (0004) | ters_isaret (kanıtlı) |
| `D05` | mutabakat | Mükerrer kayıt (0005) | mukerrer_belge (kanıtlı) |
| `D06` | ay_devri | Dönem kayması (0006: 30.10 -> 02.11) | donem_kaymasi (kanıtlı) |
| `D07` | mutabakat | EUR vs USD (0007) | Kapsam karşılaştırılamıyor |
| `D08` | mutabakat | İade/iptal çifti (0008) | Net sıfır çift |
| `D09` | mutabakat | 1'e 2 kombinasyon (0009) | bire_cok_toplam (olası) |
| `D10` | mutabakat | KDV oranı farkı (0010) | kdv_orani_farki (olası) |
| `D11` | ogrenme | Unvan varyantı 3 dönem (0011) | Kanonik unvan eşleşmesi / kural önerisi |
| `D12` | mutabakat | Açıklanamayan fark (0012) | Açıklanamayan Fark Raporu + mali müşavir uyarısı |
| `D13` | intake | Kirli dosya (parantez, ₺, VKN, 1.234) | Belirsiz 1.234 reddedilir, diğerleri temizlenir |
| `D14` | paket | Yanıtsız paket + geçmiş hedef tarihi | eskalasyon gerekli |
| `D15` | paket | Karşı taraf yanıtı (onay + itiraz) | tutar uyuşmazlığı işaretlenir |
| `D16` | fatura | Fatura sıra boşluğu (F02) | F02 (eksik GAP2026000000002) |
| `D17` | fatura | Mükerrer fatura no (F03) | F03 (hata, kanıtlı) |
| `D18` | fatura | Matematik hatası (F05) | F05 (hata, kanıtlı) |
| `D19` | fatura | Tanımsız KDV %18 (F06) | F06 (hata, kanıtlı) |
| `D20` | fatura | Gelecek tarihli fatura (F08) | F08 (hata, kanıtlı) |
| `D21` | fatura | Asıldan büyük iade (F09) | F09 (hata, kanıtlı) |
| `D22` | fatura | Kayıtsız fatura (F10) | F10 (hata, kanıtlı) |
| `D23` | fatura | Faturasız kayıt (F11) | F11 (uyarı, kanıtlı) |
| `D24` | fatura | Kur uyumsuzluğu (F12) | F12 (hata, kanıtlı) |
| `D25` | fatura | Tutar anomalisi MAD (F14) | F14 (uyarı, olası) |
| `D26` | yaslandirma | Vadesi geçmiş açık fatura (F16) | F16 (uyarı, kanıtlı) |
| `D27` | babs | Ba-Bs eşik üstü/altı (F17) | F17 (bilgi, TRY ayrı) |
| `D28` | kdv | KDV beyan farkı (F18) | F18 + belirsiz bayrak ayrı |
| `D29` | banka | Üçlü eşleştirme (tam/kısmi/eşleşmeyen) | 3 durum da ayrışır |
| `D30` | hizmet | Hizmet gideri kapanış sonrası ücret | Mevcut örnek mantığı korunur |
| `D31` | depolama | v2 yedek bozulma reddi + legacy göç | Tamper reddi + eşit satır sayısı |
