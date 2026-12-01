# Kullanım ve işletim

## Koleksiyonu oluşturma

1. **Dolaplar ve raflar** ekranında önce dolabı, sonra raflarını oluşturun.
2. **Elle kitap ekle** formu, baskı bilgileriyle ilk fiziksel kopyayı birlikte kaydeder. Eski ve ISBN’siz eserler için kitap adı yeterlidir. İkinci kopyayı kitap detayından ekleyin.
3. ISBN için **Barkod okut** ekranında kodu elle girebilir veya cihaz izin veriyorsa kamera açabilirsiniz. Aynı baskı bulunursa sistem kaç kopya olduğunu gösterir. Yeni kopya ancak **Bu baskının kopyasını ekle** seçilince oluşturulur.
4. Seri modda varsayılan raf ve kamera akışı kayıtlar arasında korunur. **Mac’e kaydedildi** bildirimi veritabanına yazıldığı anlamına gelir. **Cihazda bekleyen** kayıtlar tarayıcı deposundadır ve bağlantı gelince yeniden gönderilir. Tarayıcı verilerini silmeden önce bu sayacın sıfır olduğunu doğrulayın.
5. ISBN bilgisi henüz hazır değilse **Bekleme listesine al** işlemini kullanın. Başlıklar, ana katalogda tamamlandıktan sonra görünür.

Kopya üzerinde raf, okunma ve kişisel not bilgileri ayrı tutulur. **Arşivle**, kopyayı etkin listeden kaldırır. Arşiv görünümü kopyayı geri getirebilir. Açık ödünç varken önce iade işlemi gerekir. Ödünç ekranındaki **Geçmiş** görünümü kapanmış kayıtları gösterir. CSV ve Excel düğmeleri o anda seçili süzgeçlerle eşleşen bütün fiziksel kopyaları dışarı verir.

## Yedekler

- Uygulama çalışıyorken bugün için doğrulanmış günlük yedek olup olmadığını düzenli kontrol eder. Kapalı kalınan günlerden sonra, bir sonraki açılışta o andaki verilerin yedeği alınır.
- Günlük yedekler son yaklaşık 30 gün ve en yeni altı ay içindeki ay başına bir ek kopya olacak şekilde saklanır. Elle alınan, geri yükleme öncesi ve içe aktarılan son onar yedek korunur.
- Yedek dosyalarının geçmişi ve hata durumu **Yedekleme** ekranındadır. **Doğrula**, veritabanının ve kapak dosyalarının bütünlüğünü denetler.
- Geri yükleme mevcut koleksiyonun güvenlik yedeğini oluşturur, hedef kaydı ve kapakları doğrular, sonra tüm oturumları kapatır. Kişisel veriniz üzerinde bu işlemi sadece gerçekten geri dönmek istediğinizde onaylayın.
- **ZIP indir** bağımsız arşiv verir. Ayrı fiziksel disk için bu dosyayı harici diske saklayabilirsiniz. Otomatik harici kopyalar için özel yapılandırmada onaylanmış, yazılabilir bir dış disk klasörü tanımlanabilir. Sadece aynı SSD’de duran kopya SSD arızasına karşı koruma sağlamaz.
- Yedekler katalog, yerel kapaklar, ödünç geçmişi ve yönetici parola hashini içerir. Arşivleri kişisel dosya olarak koruyun.

## Bakım

Geliştirme ve sentetik test için aşağıdaki gibi ayrı bir veri dizini kullanın. Yedek komutları karşılık gelen arayüz işlemleriyle aynı depolama kodunu kullanır.

```sh
LIBRARY_HOME=/ayri/test-dizini .venv/bin/python manage.py library_storage init
LIBRARY_HOME=/ayri/test-dizini .venv/bin/python manage.py migrate
LIBRARY_HOME=/ayri/test-dizini .venv/bin/python manage.py test tests
.venv/bin/python -m tests.benchmark
./baslat --durum
```

Veriler `instance/live` bağlantısının işaret ettiği üretim dizinindedir. `instance/backups` doğrulanmış örnekleri ve tekrar etmeyen yedek kapak kopyalarını tutar. Kurulum anahtarı, örneğin çalıştığına dair günlük ve isteğe bağlı hizmet bilgileri `instance/` içindedir. Yedek ZIP’i başka bir Mac’te `library_storage import /disk/yedek.zip` ile geçmişe eklenebilir. Ardından uygulama arayüzünden geri yüklenebilir. Unutulan yönetici parolası için yerel bakım komutu `manage.py administrator KULLANICI --reset` parolayı Terminal’de gizli olarak ister. Parolaları sohbete, dosyalara veya komut satırı argümanlarına yazmayın.

- `catalog/` baskı, kopya, raf, ödünç, ISBN, arama ve dışa aktarma
- `accounts/` yönetici, giriş ve oturum
- `operations/` depolama, yedek ve geri yükleme
- `templates/` ve `static/` Türkçe arayüz ve yerel okuyucu
- `deploy/` Mac’te isteğe bağlı çalıştırma
- `tests/` sentetik verilerle doğrulama

## Geçerli kapsam ve olası eklemeler

Kütüphane Mac’teki Codex tarayıcısında çalışır. [Telefon bağlantısı](TELEFON.md) onaylanan ev router’ı için isteğe bağlı olarak açılabilir. Mac açılış hizmeti ve GitHub’a gönderme ayrı izin gerektirir. Yeni kurulumlarda harici ISBN kaynakları kapalı başlar. Sağlayıcı onaylandıktan sonra uygulamada ayrı ayrı seçilebilir. Google Books yanıtları geçici önizlemedir. Türkçe baskı kapsamı canlı ölçülmedi. Fiziksel kameranın kullanılabilirliği tarayıcı ve Mac kamera iznine bağlıdır.
