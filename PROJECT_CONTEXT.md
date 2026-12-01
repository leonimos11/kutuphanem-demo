# Proje yapısı

- accounts — yönetici, giriş ve oturum
- catalog — baskılar, fiziksel kopyalar, raflar, ödünç işlemleri, arama ve ISBN sağlayıcıları
- operations — depolama, yedekleme ve geri yükleme
- deploy — yerel sunucu ve isteğe bağlı telefon bağlantısı
- templates ve static — Django arayüzü ve tarayıcıda çalışan barkod okuyucu
- docs — GitHub Pages demosu ve kullanım belgeleri

GitHub Pages demosu aynı Django uygulamasını, şablonları ve SQLite veritabanını Pyodide ile tarayıcı içinde çalıştırır. Django sürümü SQLite, Waitress ve isteğe bağlı ISBN sağlayıcılarını kullanır. Canlı katalog, hesaplar ve yedekler yerel uygulama dizinindedir.
