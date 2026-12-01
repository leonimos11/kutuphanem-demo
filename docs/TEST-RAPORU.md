# Test raporu · 28 Kasım 2026

Testler ARM64 macOS üzerinde ayrı, sentetik veri dizinlerinde çalıştırıldı.

| Kontrol | Sonuç |
|---|---|
| Otomatik test paketi | 14 test geçti. İlk kurulum, CSRF, giriş ve çıkış, hız sınırı, yetkisiz istek, kitap düzenleme ve arşiv, Türkçe arama, raf, ödünç, çoklu kopya ve tekrar gönderim, kaynak hatası, CSV ve XLSX kapsandı. |
| Diskte yedek ve geri yükleme | Gerçek SQLite dosyası ve üretilmiş kapakla otomatik görev, aynı gün tekrarını önleme, güvenlik yedeği, geri dönüş, bozuk arşiv reddi ve ZIP içe aktarma doğrulandı. |
| Codex tarayıcısı | Ayrı test hesabıyla giriş, ana panel, seri ISBN formu, ilk kayıt bildirimi ve aynı baskının ikinci kopyası doğrulandı. |
| Yeniden açma | Yerel sunucu kapatılıp yeniden çalıştırıldığında aynı fiziksel kopya kimliği korundu. |
| Barkod çözümleme | Paketlenmiş ZXing WASM, sentetik bir EAN-13 görüntü karesini doğru çözdü. |
| Dış sağlayıcı | Zaman aşımı, bulunamama ve önbellek davranışları test yanıtlarıyla denetlendi. Gerçek koleksiyon bilgileri kullanılmadı. |

Her ölçüm için bir ısınma çağrısı ve 20 yerel Django istek ölçümü kullanıldı. Değerler ağ, kamera, harici ISBN ve görsel yükleme süresini içermez.

| Senaryo | 2.000 kopya p95 | 10.000 kopya p95 |
|---|---:|---:|
| Türkçe arama ve birden çok filtre | 14,1 ms | 20,8 ms |
| Sıralı tablonun ilerideki sayfası | 12,8 ms | 12,9 ms |
| Ana panel | 14,8 ms | 60,4 ms |

10.000 sentetik baskı ve kopyayla veritabanı yaklaşık 10,3 MiB, kapaklar hariç. Gerçek kamerayla çekim, iOS/Android, Mac’in fiziksel olarak yeniden başlatılması, harici disk ve canlı ISBN sağlayıcıları bu doğrulamanın kapsamına girmedi.

## Telefon bağlantısı

Toplam 18 otomatik test geçti. Telefon girişinde ev alt ağı, izinli adres, yetkili yerel aktarım, HTTPS ve güvenli çerez davranışı test edildi. Açılan gerçek yerel HTTPS adresine Mac’ten güven zinciri doğrulanarak bağlanıldı ve giriş ekranı açıldı. Telefon kamerası ve farklı yerel ağlardan bağlantı fiziksel cihaz doğrulaması gerektiriyor.
