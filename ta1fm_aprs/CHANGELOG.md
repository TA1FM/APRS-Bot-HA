# Sürüm notları

## 1.0.0-beta.2
- Telegram 10 saniye long polling; HTTP okuma zaman aşımı 20 sn.
- 429 retry_after, kademeli 5/10/20/40/60 sn hata bekleme, tekrar loglarının azaltılması, toparlanma bildirimi.
- Telegram gönderim yanıtı: Paket APRS sistemine ulaştırıldı (RF teslimi doğrulanmaz).
- Tüm kayıtlı kullanıcıların bot üzerinden geçen iletişimi: kalıcı SQLite geçmişi, arama, yön filtresi, sayfalama, CSV, silme, 7/30/90 gün saklama ve 50.000 kayıt sınırı.
- Haberleşme geçmişi tam veri yedeğine dahil edilir; kayıt ve yardım ekranlarında denetim bilgilendirmesi.
- Sabit konum/comment ve ayrı status beacon: ayarlanabilir sembol, periyotlar, ilk gönderim, manuel ve Telegram yönetici komutları. Varsayılan kapalı.
- Mevcut yerel uygulama slug'ı ve /data korunur. GitHub depo yapısı hazır.

## 1.0.0-beta.1
- Windows BETA3 motorundan Home Assistant Ingress uygulamasına geçiş.
