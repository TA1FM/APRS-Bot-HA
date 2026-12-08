# TA1FM APRS Bot – Home Assistant

Home Assistant OS üzerinde çalışan çok kullanıcılı APRS–Telegram haberleşme köprüsü ve otomatik QSL kart sistemi.

**Güncel sürüm:** 1.0.0-beta.2


## 📡 APRS BOT ÇAĞRI İŞARETİ: **TA1FM-2**

> [!IMPORTANT]
> APRS üzerinden botumuza mesaj göndermek, Telegram kullanıcılarına ulaşmak veya QSL kartı istemek için **alıcı (To/Destination) alanına `TA1FM-2` yazın.** `-2` SSID'sini unutmayın.

| İşlem | APRS alıcısı | Örnek mesaj |
|---|---|---|
| Telegram kullanıcısına mesaj | **TA1FM-2** | `@TA1FM-7 Merhaba` |
| Normal Telegram kullanıcısına mesaj | **TA1FM-2** | `@ALI Merhaba` |
| QSL kartı isteği (anahtar kelime 73 ise) | **TA1FM-2** | `73` |

Telegram adresi: **[@ta1fm_aprs_bot](https://t.me/ta1fm_aprs_bot)**

## Telegram botuna kayıt ve erişim

📲 **[TA1FM APRS Bot – @ta1fm_aprs_bot](https://t.me/ta1fm_aprs_bot)**

Mevcut TA1FM hizmetini kullanmak için bağlantıyı açın, Telegram'da **Başlat (Start)** düğmesine basın veya `/start` yazın. Amatör telsizciler `1`, normal kullanıcılar `2` seçeneğiyle kayıt olabilir. Kayıt ve haberleşme, yöneticinin belirlediği izinlere tabidir. Yalnızca mesajlaşma hizmetini kullanmak isteyenlerin Home Assistant kurmasına gerek yoktur.

Kendi Home Assistant botunuzu kuruyorsanız kendi Telegram botunuzu ve tokenınızı kullanın.

## Kullanım kılavuzu

📖 **[Türkçe APRS ve Telegram Kullanım Kılavuzu](KULLANIM_KILAVUZU.md)**

Telegram kaydı, amatör ve normal kullanıcılar, iki yönlü APRS mesajlaşması, örnek mesajlar, QSL kartı, yönetici komutları ve sorun giderme adımları.

## Özellikler

- APRS-IS üzerinden çift yönlü Telegram mesajlaşması
- Amatör telsizci ve normal kullanıcı kayıtları
- Kullanıcıya özel yönlendirme, RX/TX yetkileri ve yönetici onayı
- Telegram üzerinden butonlu uzaktan yönetim
- Otomatik QSL kart üretimi ve FTP yüklemesi
- Kalıcı haberleşme geçmişi, filtreleme ve CSV dışa aktarma
- Sabit konum, comment ve status gönderimi
- Telegram uzun sorgulama ve bağlantı hatalarına karşı yeniden deneme
- Home Assistant üzerinden web kontrol paneli, yedekleme ve geri yükleme

## Desteklenen sistemler

Home Assistant OS, ARM64 (Raspberry Pi 4) ve AMD64. Uygulama ayrı bir konteynerde çalışır; kontrol paneli Home Assistant Ingress üzerinden açılır.

## Kurulum

1. Home Assistant'ta **Ayarlar → Uygulamalar → Uygulama yükle** bölümünü açın.
2. Sağ üstteki üç nokta menüsünden depo ekleme bölümüne girin.
3. `https://github.com/TA1FM/APRS-Bot-HA` adresini ekleyin.
4. TA1FM APRS Bot uygulamasını seçip yükleyin.
5. Web panelini açın, kendi APRS-IS, Telegram ve gerekiyorsa FTP bilgilerinizi girin.
6. Ayarları kaydedip botu başlatın.

Yerel kurulumdan GitHub sürümüne geçiyorsanız önce tam veri yedeği alın, eski botu durdurun ve yeni uygulamada yedeği geri yükleyin. Eski uygulamayı yeni kurulum doğrulanmadan silmeyin. Aynı Telegram tokenıyla iki botu aynı anda çalıştırmayın.

## Güncelleme

Yeni sürümler Home Assistant uygulama yöneticisi üzerinden yüklenebilir. Güncellemeden önce tam veri yedeği almanız önerilir.

## Güvenlik ve kullanım

APRS haberleşmesi açık bir sistemdir. Bot üzerinden geçen haberleşme, kötüye kullanımın önlenmesi amacıyla yönetici tarafından denetlenebilir. Kullanıcılar amatör telsizcilik mevzuatına uymalıdır. Sistem acil yardım hizmetlerinin yerine geçmez. Kişisel ayarlar, şifreler, tokenlar ve kullanıcı kayıtları bu depoya yüklenmemelidir.

## Sürüm durumu

BETA2 geliştirme sürümüdür. Sürüm notları ve ayrıntılı kurulum bilgileri uygulama klasöründe yer alır.

**Sorularınız için Bana [Telegram dan](http://t.me/ta1fm) ulaşabilirsiniz.** 
 
Geliştirici: **TA1FM**  
73!
