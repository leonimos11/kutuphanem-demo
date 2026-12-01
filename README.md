# Kütüphanem

Türkçe bir kişisel kütüphane uygulaması. Kitap baskılarını, fiziksel kopyaları, rafları ve ödünç kayıtlarını ayrı tutar.

[Tarayıcı demosunu aç](https://leonimos11.github.io/kutuphanem-demo/)

Demo örnek bir katalogla açılır. Kitap ekleyebilir, düzenleyebilir, raflara göre filtreleyebilir ve ödünç durumunu yönetebilirsiniz. Değişiklikler tarayıcının yerel deposunda saklanır. Demo sunucu veya API anahtarı gerektirmez.

## Django uygulamasını yerelde çalıştırma

Python 3.13 ve trigram destekli SQLite FTS5 ile doğrulandı. macOS'te proje dizininde şu komutu çalıştırın.

```sh
./baslat --arka-plan
```

[127.0.0.1:8766](http://127.0.0.1:8766/) adresini açıp yerel yönetici hesabınızı oluşturun. Veriler ve isteğe bağlı sağlayıcı ayarları, Git dışında bırakılan özel uygulama dizininde tutulur.

[Kullanım ve bakım](docs/KULLANIM.md) · [Telefon kurulumu](docs/TELEFON.md) · [Test raporu](docs/TEST-RAPORU.md)
