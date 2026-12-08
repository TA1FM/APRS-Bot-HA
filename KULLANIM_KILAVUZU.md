# TA1FM APRS Bot – Kullanım Kılavuzu

**Home Assistant Edition 1.0 BETA2**

Bu kılavuz, Telegram ile APRS arasında mesaj göndermek ve almak, QSL kartı istemek ve sistemi yönetmek isteyen kullanıcılar için hazırlanmıştır.

> Örneklerde botun çağrı işareti **TA1FM-2** olarak kullanılmıştır. Kendi botunuzu kurduysanız örneklerdeki bot çağrısını kendi çağrınızla değiştirin. Diğer çağrı işaretleri ve kullanıcı adları anlatım amaçlıdır; yalnızca kendi yetkili istasyonlarınızla test edin.

## 📡 APRS BOT ÇAĞRI İŞARETİ: **TA1FM-2**

> [!IMPORTANT]
> APRS üzerinden botumuza mesaj göndermek, Telegram kullanıcılarına ulaşmak veya QSL kartı istemek için **alıcı (To/Destination) alanına `TA1FM-2` yazın.** `-2` SSID'sini unutmayın.

| İşlem | APRS alıcısı | Örnek mesaj |
|---|---|---|
| Telegram kullanıcısına mesaj | **TA1FM-2** | `@TA1FM-7 Merhaba` |
| Normal Telegram kullanıcısına mesaj | **TA1FM-2** | `@ALI Merhaba` |
| QSL kartı isteği (anahtar kelime 73 ise) | **TA1FM-2** | `73` |

Telegram adresi: **[@ta1fm_aprs_bot](https://t.me/ta1fm_aprs_bot)**

## İçindekiler

- [Sistem nasıl çalışır?](#1-sistem-nasıl-çalışır)
- [Telegram'a kayıt](#2-telegrama-kayıt)
- [Amatör telsizciler için mesajlaşma](#3-amatör-telsizciler-için-mesajlaşma)
- [Normal kullanıcılar için mesajlaşma](#4-normal-kullanıcılar-için-mesajlaşma)
- [Otomatik QSL kartı](#5-otomatik-qsl-kartı)
- [Telegram komutları](#6-telegram-komutları)
- [Home Assistant kontrol paneli](#7-home-assistant-kontrol-paneli)
- [Sorun giderme](#8-sorun-giderme)
- [Güvenlik ve kullanım kuralları](#9-güvenlik-ve-kullanım-kuralları)

## 1. Sistem nasıl çalışır?

```mermaid
flowchart LR
  T[Telegram kullanıcısı] <-->|İnternet| B[TA1FM APRS Bot]
  B <-->|İnternet| I[APRS-IS ağı]
  I <-->|Uygun mesaj geçidi| R[RF APRS istasyonu]
  I <--> A[İnternet APRS istemcisi]
```

Bot, Telegram ve APRS-IS arasında köprü görevi görür. APRS istasyonunuzun Telegram uygulaması kullanmasına gerek yoktur. Telegram kullanıcısı ise botla özel sohbet üzerinden haberleşir.

RF üzerinden mesaj alışverişi için bölgedeki iGate altyapısının gerekli yönde mesaj aktarımını desteklemesi gerekir. Her iGate çift yönlü değildir. Bot tek başına RF yayını yapmaz; LoRa ve klasik APRS istasyonları, uygun geçit altyapısı üzerinden erişilebilir.

## 2. Telegram'a kayıt

**TA1FM Telegram botu: [@ta1fm_aprs_bot](https://t.me/ta1fm_aprs_bot)**

1. [https://t.me/ta1fm_aprs_bot](https://t.me/ta1fm_aprs_bot) bağlantısını açın.
2. Telegram'da **Başlat (Start)** düğmesine basın veya `/start` yazın.
3. Amatör telsizciyseniz `1`, normal kullanıcıysanız `2` seçeneğini girin ve aşağıdaki kayıt adımlarını izleyin.

Mevcut TA1FM hizmetine kayıt olmak için Home Assistant kurmanız gerekmez. Kayıtlar kapalıysa veya yönetici onayı gerekiyorsa botun bildirimini takip edin. Grup yerine botun **özel sohbetini** kullanın. Kendi kurduğunuz bot için kendi bot bağlantınızı kullanın.

### Amatör telsizci kaydı

1. `/start` yazın.
2. Amatör telsizci seçeneği için `1` yazın.
3. Kendi çağrı işaretinizi SSID dahil girin. Örnek: `TA1FM-7`.
4. Kayıt durumunu kontrol edin. Yönetici onayı açıksa onay bekleyin.
5. `/help` ile yardım mesajını açın.

Kayıt yapılan çağrı işareti Telegram hesabınızla eşleştirilir. Doğrudan APRS mesajlarını almak için kayıtlı SSID'nin de doğru olması gerekir.

### Normal kullanıcı kaydı (amatör telsizci olmayan yakınlar)

1. `/start` yazın.
2. Normal kullanıcı seçeneği için `2` yazın.
3. Kullanıcı adı belirleyin. Örnek: `ALI`.
4. Amatör telsizci yakınınızın çağrı işaretini girin. Örnek: `TA1FM`.
5. Kayıt durumunu kontrol edin.

Kullanıcı adı 3–12 karakterden oluşmalı, ASCII harfle başlamalı ve yalnızca ASCII harf, rakam veya alt çizgi içermelidir. Amatör çağrı işaretine benzeyen adlar kullanılamaz.

Normal kullanıcılar varsayılan olarak mesaj alabilir (RX açık), ancak APRS'ye gönderemez (TX kapalı). Yönetici, mevzuata uygun olduğu durumlarda TX yetkisini açabilir. Bağlı amatör çağrının diğer SSID'leri de kabul edilir; başka istasyonlara mesaj gönderilemez.

### Kayıt durumları

| Durum | Anlamı |
|---|---|
| Aktif | Hesap RX/TX yetkilerine göre kullanılabilir. |
| Onay bekliyor | Yönetici onayı gereklidir. |
| Engelli | Normal kullanıcı işlemleri kullanılamaz. |

`/start` kayıtlı hesabın durumunu gösterir, `/cancel` devam eden kayıt işlemini iptal eder. Yeni kayıtlar yönetici tarafından kapatılabilir. BETA2 kapasitesi en fazla 30 kayıtlı kullanıcıdır.

## 3. Amatör telsizciler için mesajlaşma

### 3.1 Telegram'dan APRS istasyonuna mesaj gönderme

Telegram botuna aşağıdaki biçimde yazın:

```text
/aprs HEDEF_CAGRI MESAJ
```

Örnek:

```text
/aprs TA1FM-9 Merhaba, konumunuz uygun mu?
```

Kayıtlı kullanıcı TA1FM-7 ise hedef APRS istasyonunda mesaj yaklaşık şöyle görünür:

| Alan | İçerik |
|---|---|
| Gönderen | TA1FM-2 (bot) |
| Alıcı | TA1FM-9 |
| Mesaj | @TA1FM-7 Merhaba, konumunuz uygun mu? |

Botun çağrı işareti gönderen olarak kullanılır. Yönetici dışındaki kayıtlı kullanıcıların kimliği mesajın başına otomatik eklenir.

Başarılı gönderimde Telegram'da şu cevap görünür:

> Paket APRS sistemine ulaştırıldı

Bu cevap paketin aktif APRS-IS bağlantısına yazıldığını bildirir. Hedef istasyonun mesajı aldığı veya okuduğu doğrulanmış değildir.

### 3.2 APRS istasyonundan Telegram kullanıcısına yanıt

APRS cihazınızın normal mesaj gönderme ekranını açın. **Alıcı** ve **Mesaj** alanlarına aşağıdaki değerleri girin:

| Alan | İçerik |
|---|---|
| Alıcı | TA1FM-2 |
| Mesaj | @TA1FM-7 Merhaba, mesajinizi aldim. |

Başına `@` koyduğunuz çağrı işareti, mesajın yönlendirileceği Telegram hesabıdır. Mesajın tamamını tek satır olarak yazın. APRS tarafında `/aprs` komutu kullanılmaz.

Kayıtlı TA1FM-7 kullanıcısı Telegram'da örneğin şu bildirimi alır:

```text
📡 APRS mesajı
Gönderen: TA1FM-9
Alıcı: TA1FM-7
Mesaj: Merhaba, mesajinizi aldim.

Yanıt: /aprs TA1FM-9 mesajınız
```

### 3.3 Alternatif: Kayıtlı çağrıya doğrudan APRS mesajı

Amatör Telegram kullanıcısı için bot üzerinden açık adresleme dışında, doğrudan kayıtlı çağrıya da mesaj gönderilebilir:

| Alan | İçerik |
|---|---|
| Alıcı | TA1FM-7 |
| Mesaj | Merhaba, nasilsiniz? |

Mesaj APRS-IS üzerinden bota ulaşırsa aktif, RX yetkili kayıtlı hesabın Telegram sohbetine kopyalanır. Bot başka istasyon adına ACK üretmez. Bu yöntemde kayıtlı çağrı ve SSID birebir eşleşmelidir. Yeni kayıt veya RX değişikliği sonrasında doğrudan mesajlar ulaşmıyorsa APRS-IS filtresinin yenilenmesi için yönetici yeniden bağlantı kurabilir.

**Öneri:** Bot çağrısına `@KULLANICI mesaj` biçiminde gönderim, hedef Telegram hesabını açıkça belirtir ve QSL işlemiyle karışmaz.

## 4. Normal kullanıcılar için mesajlaşma

Örnek: ALI isimli Telegram kullanıcısı TA1FM çağrısına bağlı olsun.

### 4.1 APRS'den normal kullanıcıya mesaj gönderme

TA1FM veya ona ait SSID'lerden, örneğin TA1FM-9 istasyonundan:

| Alan | İçerik |
|---|---|
| Alıcı | TA1FM-2 |
| Mesaj | @ALI Eve dogru geliyorum. |

ALI, Telegram üzerinden bildirimi alır. Yalnızca ALI'nin kaydına bağlı TA1FM çağrısı ve onun SSID'leri bu hesaba mesaj yönlendirebilir.

### 4.2 Telegram'dan APRS'ye yanıt

Normal kullanıcının TX yetkisi yönetici tarafından açılmışsa ve kullanım yürürlükteki kurallara uygunsa:

```text
/aprs TA1FM-9 Tamam, mesajini aldim.
```

APRS istasyonuna bot çağrısından şu içerik gönderilir:

```text
@ALI Tamam, mesajini aldim.
```

Bağlı çağrının diğer SSID'lerine de gönderim mümkündür. Başka bir amatör çağrıya gönderim reddedilir.

| İşlem | Amatör kullanıcı | Normal kullanıcı |
|---|---|---|
| Varsayılan RX | Açık | Açık |
| Varsayılan TX | Açık | Kapalı |
| Telegram'dan APRS'ye hedef | Geçerli APRS çağrıları | Yalnızca bağlı çağrı ve SSID'leri (TX açık ise) |
| APRS'den Telegram'a adresleme | Kayıtlı çağrıya doğrudan veya bot adresine @ÇAĞRI | Bot adresine @KULLANICI |

### Mesaj uzunluğu ve karakterler

- APRS mesajı en fazla 67 ASCII karakterdir; otomatik eklenen `@KULLANICI ` etiketi de bu sınıra dahildir.
- Türkçe harfler ASCII karşılıklarına dönüştürülür; emoji gibi ASCII dışı karakterler kaldırılabilir.
- Telegram'dan gönderilen mesajlarda `{ }`, `|` ve `~` kullanılmamalıdır.
- Kullanıcı mesajı sınırı aşarsa bot uyarı verir. Yönetici mesajları 67 karaktere kısaltılabilir.
- RX mesaj alma, TX mesaj gönderme yetkisidir. Birinin açık olması diğerinin de açık olduğu anlamına gelmez.

## 5. Otomatik QSL kartı

QSL hizmetinden yararlanmak için Telegram kaydı gerekmez.

TA1FM örnek hizmetinde anahtar kelime **73** ise APRS mesaj ekranından:

| Alan | İçerik |
|---|---|
| Alıcı | TA1FM-2 |
| Mesaj | 73 |

Bot, QSL açık ve geçerli istek koşulları sağlanmışsa kart oluşturur. FTP ve web yayın ayarları doğru ise APRS üzerinden kart bağlantısı gönderilir.

TA1FM QSL sayfası: [www.qsl.net/ta1fm/aprs/](https://www.qsl.net/ta1fm/aprs/)

Çağrı işaretinizle arama yapabilirsiniz. Ana çağrı (ör. TA1FM) tüm SSID'lerini, tam çağrı (ör. TA1FM-9) yalnız ilgili SSID'yi gösterir.

Kendi kurulumunuzda fabrika anahtar kelimesi `QSL` olup yönetici bunu değiştirebilir. `73` yalnızca bir ayar örneğidir. Bir çağrı için bekleme süresi ve 24 saatte bir kart sınırı ayarlanabilir. Anahtar kelime zorunluluğu kapatılırsa uygun normal bot mesajları da QSL üretebilir.

Normal QSL istekleri için `@` kullanılmaz. `@KULLANICI mesaj` özel yönlendirme biçimidir ve QSL oluşturmaz.

## 6. Telegram komutları

### Her kullanıcı için

| Komut | İşlev |
|---|---|
| `/start` | Kayıt işlemi veya mevcut hesap durumu |
| `/help` | Yardım |
| `/cancel` | Devam eden kaydı iptal et |
| `/aprs TA1FM-9 Merhaba` | Yetki varsa APRS mesajı gönder |

### Yalnızca yönetici için

Yönetici kendi Telegram Chat ID'si ile tanımlanır. `/admin` komutu butonlu yönetim menüsünü açar.

| Komut | İşlev |
|---|---|
| `/admin` | Yönetici menüsü |
| `/status` | Sistem ve bağlantı durumu |
| `/stats` | İstatistikler |
| `/users` | Kullanıcılar ve seçim butonları |
| `/info ALI` | Hesap bilgileri ve yetki butonları |
| `/approve ALI` | Bekleyen kaydı onayla |
| `/block ALI` / `/unblock ALI` | Engelle / engeli kaldır |
| `/delete ALI` / `/remove ALI` | Kullanıcı kaydını sil |
| `/rxon ALI` / `/rxoff ALI` | Mesaj alma yetkisini aç / kapat |
| `/txon ALI` / `/txoff ALI` | Mesaj gönderme yetkisini aç / kapat |
| `/regon` / `/regoff` | Yeni kayıtları aç / kapat |
| `/approvalon` / `/approvaloff` | Yeni kayıtlar için yönetici onayını aç / kapat |
| `/qslon` / `/qsloff` | Otomatik QSL hizmetini aç / kapat |
| `/keyword 73` | QSL anahtar kelimesini değiştir |
| `/beacon` | Ayarlı konum ve comment paketini gönder |
| `/sendstatus` | Ayarlı status metnini gönder |
| `/reconnect` | APRS-IS yeniden bağlantı talebi |
| `/logs` / `/errors` | Gizlenmiş son 20 olay / hata |
| `/backup` | Sunucuda kullanıcı JSON yedeği oluştur |

`/backup` Telegram'a tam veri ZIP'i göndermez. Tam yedek için Home Assistant web panelini kullanın. `/delete` hesabı siler; kayıt açıksa kullanıcı tekrar kayıt olabilir.

## 7. Home Assistant kontrol paneli

Home Assistant'ta TA1FM APRS uygulamasını açın. Yönetici yetkisi gereklidir.

| Sekme | İşlev |
|---|---|
| Genel durum | Botu başlatma/durdurma, durum ve manuel APRS mesajı |
| QSL & Kurallar | Anahtar kelime, otomatik QSL ve bekleme sınırları |
| APRS-IS | Bağlantı ve çağrı ayarları |
| FTP & Web | Kartların web sunucusuna yüklenmesi |
| Telegram | Bot tokenı, yönetici Chat ID, kayıt ve onay ayarları |
| Kullanıcılar | Hesap, bağlı çağrı, RX/TX ve onay yönetimi |
| Yedek & Aktar | Tam veri ZIP yedeği ve geri yükleme |
| Beacon & Konum | Sabit konum, comment, status, sembol ve aralıklar |
| Haberleşme Geçmişi | Gönderen, alıcı, mesaj, yön, zaman ve işlem durumu |
| Loglar | Çalışma olayları ve hatalar |

Haberleşme geçmişi yöneticiye açıktır. Arama, yön filtreleme ve CSV dışa aktarma vardır. Varsayılan saklama 30 gün, seçenekler 7/30/90 gündür; en fazla 50.000 kayıt saklanır.

Beacon ve status otomatik gönderimi varsayılan olarak kapalıdır. Periyotlar 5–1440 dakika olarak seçilebilir. Koordinatlar herkese açık APRS haritasında yayınlanır; gerçek istasyon konumunu yalnızca yayınlamak istiyorsanız girin.

İlk kurulum ve güncelleme için [proje ana sayfasına](README.md) bakın. Güncellemeden önce tam veri yedeği alın. Aynı token ile iki bot çalıştırmayın.

## 8. Sorun giderme

| Sorun | Kontrol |
|---|---|
| Bot Telegram'da cevap vermiyor | Bot çalışıyor mu, Telegram açık mı, token doğru mu, özel sohbet kullanılıyor mu? Yönetici logları kontrol etsin. |
| APRS gönderim yetkiniz yok | /start ile kayıt durumunu kontrol edin; yönetici TX yetkisini kontrol etsin. |
| APRS gönderimi başarısız | APRS-IS bağlı mı? Geçerli passcode var mı? Bot çağrısı ile APRS kullanıcı adı aynı mı? |
| Paket ulaştırıldı ama istasyonda görünmüyor | Hedef çağrı/SSID, istasyon bağlantısı ve uygun RF geçidi kontrol edilmeli. Bildirim teslimat garantisi değildir. |
| APRS yanıtı Telegram'a ulaşmıyor | Bot alıcısını, @etiketini, kayıt durumunu, RX yetkisini ve normal kullanıcıda bağlı çağrıyı kontrol edin. |
| Doğrudan çağrıya mesaj ulaşmıyor | Kayıtlı SSID birebir aynı olmalı; yönetici APRS-IS filtresi için yeniden bağlantı kurabilir. |
| QSL kartı oluşmuyor | QSL açık mı, anahtar kelime doğru mu, bekleme/24 saat sınırı doldu mu? |
| QSL bağlantısı açılmıyor | FTP yüklemesi, uzak klasör ve web adresi kontrol edilmeli. |
| Telegram 429 veya bağlantı hatası | BETA2 artan bekleme ve retry_after uygular. Başarısız gönderimler için otomatik teslim garantisi yoktur. |

**BETA2'ye özgü not:** Kaynak kodunda TA1FM (SSID olmadan) çağrısından bot adresine gelen normal, etiketsiz mesajların işlenmesini engelleyen özel bir kontrol bulunmaktadır. Bu durum QSL testini etkileyebilir. Açık `@KULLANICI` yönlendirmesi bu kontrolden önce işlenir.

## 9. Güvenlik ve kullanım kuralları

- APRS açık bir haberleşme sistemidir. Gizli bilgi, parola veya kişisel veri göndermeyin.
- Bot üzerinden geçen mesajlar kötüye kullanımın önlenmesi için yönetici tarafından kaydedilebilir ve denetlenebilir.
- Kayıtta çağrı biçimi doğrulanır, fakat çağrı işaretinin gerçek sahibi otomatik olarak doğrulanmaz. Yönetici onayı ve kullanıcı denetimi önerilir.
- Normal kullanıcıların TX yetkisinin teknik olarak açılabilmesi, RF yayın yetkisi verildiği anlamına gelmez. Ülkenizdeki amatör telsizcilik kurallarına ve lisans koşullarına uyun.
- Token, FTP şifresi ve kişisel yedekleri paylaşmayın.
- Sistem acil yardım veya garantili teslimat hizmeti değildir.

---

**TA1FM – 73!**
