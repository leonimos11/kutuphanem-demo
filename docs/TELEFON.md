# Telefonla barkod okutma

Yerel Django sürümünde, telefon ve sunucu aynı onaylı yerel ağdayken telefondan HTTPS üzerinden barkod okutulabilir. Görüntü tarayıcıda işlenir. Bu özellik macOS ağ araçları, Node.js ve OpenSSL gerektirir.

- Bağlantıyı açmak için ./baslat --telefon çalıştırın.
- ./baslat --telefon-durum komutuyla HTTPS adresini görüntüleyin.
- Gerekli yerel sertifikayı güvenli bir yolla aktarın ve telefonunuzun sertifika ayarlarında doğrulayın.
- HTTPS adresinde uygulamaya giriş yapıp **Barkod okut** ekranında kamerayı açın.
- ./baslat --telefon-kapat komutuyla telefon girişini kapatın.

[Android sertifika ayarları](https://support.google.com/pixelphone/answer/2844832) · [iOS sertifika güveni](https://support.apple.com/en-ie/102390)
