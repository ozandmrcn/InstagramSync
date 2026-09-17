# Instagram Sohbet Arşivi

Instagram'dan indirdiğin veri ZIP'lerini tarayıp modern, tamamen bağımsız bir web arayüzüne dönüştüren Python tabanlı araç. Harici bağımlılık gerektirmez — sadece Python 3.x standart kütüphanesi ile çalışır.

## Özellikler

- **Otomatik ZIP Tarama** — `newdata/` klasörüne Instagram ZIP'lerini koyun, script gerisini halleder
- **Artan Senkronizasyon** — Yeni ZIP'ler mevcut sohbetlerle birleştirilir, eski mesajlar korunur
- **Instagram Kullanıcısı Tespiti** — Hesap silme/engelleme durumlarını algılar, orijinal ismi korur
- **Medya Desteği** — Fotoğraf, video, ses mesajları, belgeler
- **Koyu/Aydınlık Mod** — Instagram gradient tema, tercih localStorage'da saklanır
- **Arama** — Tek sohbet içi + tüm sohbetler arası global arama
- **Sayfalama** — Büyük sohbetler otomatik sayfalara bölünür
- **Medya Galerisi** — Tüm medyayı ızgara görünümünde tarayın
- **Modal Görüntüleyici** — Tam ekran, thumbnail şeridi, "Mesaja git" butonu
- **Derin Bağlantı** — Belirli bir mesaja URL ile doğrudan erişim
- **Otomatik Yedekleme** — Her çalıştırmada önceki index.html yedeklenir

## Kurulum

Python 3.7+ yeterlidir. Harici paket gerekmez.

```bash
cd InstagramSync/
```

## Kullanım

### 1. Yedeklerinizi Hazırlayın

Instagram'dan indirdiğin ZIP dosyalarını `newdata/` dizinine koyun:

```
InstagramSync/
  newdata/
    instagram-kullaniciadi-YYYY-MM-DD-XXXXX.zip
```

### 2. Scripti Çalıştırın

```bash
python sync.py
```

### 3. Sonuçları Açın

`synceddata/index.html` dosyasını tarayıcıda açın.

## Çıktı Yapısı

```
synceddata/
  index.html                    # Ana sayfa — sohbet kartları
  search_index.json             # Global arama indeksi
  backups/                      # Otomatik yedekler (maks. 5)
  html/
    {slug}.html                 # Her sohbet için bağımsız HTML sayfası
  json/
    {slug}.json                 # Ayrıştırılmış mesaj verisi
  media/
    {sohbet_adi}/               # Kopyalanan medya dosyaları
```

## Web Arayüzü Özellikleri

### Sohbet Sayfası

- **Mesaj Balonları** — Gönderilen mesajlar (mavi, sağ), alınan mesajlar (gri, sol)
- **Tarih Ayırıcıları** — Gün bazında yapışkan göstergeler
- **Sistem Mesajları** — Video arama, grup değişiklikleri
- **Boş Mesajlar** — Tek seferlik medya veya silinmiş mesajlar

### Arama

- **Sohbet İçi Arama** — Mesaj balonlarında eşleşmeleri vurgular
- **Global Arama** — Tüm sohbetlerde eş zamanlı arama
- **Çapraz Navigasyon** — Başka bir sohbetin sonucuna tıklandığında o sayfaya gidilir

### Medya

- **Medya Galerisi** — FAB butonu ile tüm medyayı ızgara görünümünde tarayın
- **Modal Görüntüleyici** — Tam ekran, sol-sağ gezinme, thumbnail şeridi, "Mesaja git"
- **Video Küçük Resimleri** — Otomatik olarak canvas ile üretilir

### Tema

- Koyu mod (varsayılan)
- Aydınlık mod
- Instagram gradient vurguları
- Sistem tercihini otomatik algılama

## Instagram Kullanıcısı Tespiti

Bir kullanıcı hesabını sildiğinde veya engellendiğinde Instagram adını "Instagram Kullanıcısı" olarak değiştirir. Bu araç:

- Kullanıcı ID'sine göre otomatik eşleşme yapar
- Orijinal ismi korur
- Sohbet listesinde ✦ işareti ile isim değişikliğini belirtir

## Senkronizasyon Davranışı

- Mevcut sohbetler JSON'dan yüklenir
- Yeni verilerle birleştirilir (tekrarlar temizlenir)
- `newdata/`'da olmayan eski sohbetler korunur
- Her çalıştırmada önceki index.html yedeklenir (maks. 5 yedek)

## Sohbet Dosyası Formatı

Instagram ZIP'leri şu yapıda olmalıdır:

```
your_instagram_activity/messages/inbox/{kullaniciadi}_{id}/
  message_1.html
  photos/{medya_id}.jpg
  videos/{medya_id}.mp4
  audio/{medya_id}.mp4
```

## Gereksinimler

- Python 3.7+
- Harici bağımlılık yok (sadece standart kütüphane)
