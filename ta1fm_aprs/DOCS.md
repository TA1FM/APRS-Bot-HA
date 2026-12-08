# TA1FM APRS Bot – Home Assistant Sürümü

**Sürüm:** 1.0.0-beta.2

Home Assistant OS üzerinde APRS-IS ve Telegram arasında çift yönlü mesajlaşma, otomatik QSL kartı üretimi, FTP yüklemesi, kullanıcı yönetimi, kalıcı haberleşme geçmişi ve sabit konum/status gönderimi sağlar.

## İlk kurulum

1. Uygulamayı yükleyin ve başlatın. Web kontrol panelini açın.
2. APRS-IS, Telegram ve gerekiyorsa FTP ayarlarını kendi bilgilerinizle doldurun. Eski kurulumdan aktarım yapıyorsanız tam veri yedeğini geri yükleyin.
3. Ayarları kontrol edin ve Genel durum sekmesinden botu başlatın.
4. İsteğe bağlı olarak önyüklemede başlatma, gözetim ve kenar çubuğunda gösterme seçeneklerini etkinleştirin.

Aynı Telegram tokenıyla birden fazla botu eş zamanlı çalıştırmayın. İlk kurulumda bot motoru kapalıdır. Kalıcı veriler `/data` dizininde saklanır. Yeni sürüme geçmeden önce tam veri yedeği alın.

Haberleşme geçmişi yöneticiye açıktır. APRS üzerinden yayınlanan bilgiler herkese açık olabilir. Amatör telsizcilik mevzuatına uyun; acil yardım için bu sisteme tek başına güvenmeyin.

Ayrıntılı kurulum ve geçiş bilgileri: [KURULUM_TR.txt](../KURULUM_TR.txt).
