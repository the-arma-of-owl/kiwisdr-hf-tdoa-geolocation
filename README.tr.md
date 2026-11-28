# KiwiSDR HF TDoA Konum Bulma — halka açık SDR'larla kısa dalga vericilerinin yerini bulun

<p align="center"><img src="docs/demo.gif" alt="GRGN tanıtımı" width="100%"></p>

[English](README.md) · **Türkçe** · [Русский](README.ru.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · [हिन्दी](README.hi.md)

> ⚠️ **Halen geliştirme aşamasında.** Bu aktif bir araştırma prototipidir. Yöntemler, doğruluk rakamları ve arayüz sık değişir.

**GRGN** (Küresel RF Konumlama Ağı), bir HF (kısa dalga, 3–30 MHz) radyo vericisinin yerini, halka açık **KiwiSDR**
ağındaki GPS zaman damgalı kayıtlar arasındaki **varış zamanı farkı (TDoA)** ile bulur. **İyonosferi** (çok sekmeli gök dalgası)
modeller, konumu bilinen vericilerle kendini sürekli doğrular ve her sonucu **hata tahmini ve %95 güven alanı** ile verir.

## Özellikler
- **Çok sekmeli gök dalgası çözücüsü** — alıcı başına sekme sayısı, canlı iyonosondadan iyonosfer yüksekliği, çok başlangıçlı arama ve
  *rakip/ayna çözüm* tespiti (iki yer neredeyse eşit uyuyorsa sonuç *belirsiz* olarak işaretlenir).
- **Darbe ve ses yöntemleri** — zaman istasyonları (RWM, WWV…) için µs düzeyinde darbe kenarı; yayın/konuşma/müzik için zarf **GCC-PHAT**
  ve tüm çiftlerin ortak ağırlıklı en küçük kareler çözümü.
- **Akıllı alıcı seçimi** — GDOP'a göre en iyi ≤ 6 KiwiSDR; GPS sağlığı ve yazılım sürümü dikkate alınır, yük yayılır.
- **Canlı küresel iyonosfer** — PyIRI (IRI) arka planı, gerçek zamanlı GIRO iyonosondalarıyla düzeltilir.
- **Konumu bilinen vericiler** — EiBi çizelgeleri + KiwiSDR TDoA referans listesi (≈1 600 saha, 6 000 yayın).
- **Kendini doğrulama kampanyası** — yayındaki bilinen vericileri otomatik ölçer, alıcı gecikmelerini öğrenir (Kalman), DCF77 yer dalgasıyla kalibre eder.
- **Kapsama haritası** — dünyanın her yerinde en iyi 6 alıcıyla beklenen konum hatası.
- **Dinleme katmanı** — tarayıcıda tek KiwiSDR'dan canlı ses, WAV kayıt, çözücüler (Mors, RTTY, APRS, EAS/SAME, DTMF).
- **3B web arayüzü** — CesiumJS küre, açık tasarım (arayüz Türkçe).
- **Agent'a hazır** — `AGENTS.md`, tek komut `bin/grgn`, yapay zekâ asistanları için **MCP sunucusu**, eski veri ve güncellemeleri bulan `doctor`.

## Şimdiye kadarki sonuçlar (dürüst rakamlar)
| Test | Yöntem | Alıcı | Hata | %95 alan |
|---|---|---|---|---|
| DCF77 77,5 kHz (yer dalgası) | korelasyon | 5 | 6 km | – |
| RWM 9996 kHz (Moskova) | darbe, çok sekmeli | 8 | **3 km** | 75 km |
| RWM 4996 kHz | darbe, çok sekmeli | 5 | 45 km (*belirsiz* işaretli) | 875 km |
| WWV 5000 kHz (ABD) | darbe, çok sekmeli | 5 | 63 km | 129 km |
| Radio Gloria 6140 kHz (yayın) | ses GCC-PHAT | 8–9 | 26–30 km | 350–390 km |

HF'de tipik doğruluk **onlarca km**'dir; alıcı geometrisine, frekansa ve iyonosfere çok bağlıdır.

## Hızlı başlangıç
```bash
git clone https://github.com/the-arma-of-owl/kiwisdr-hf-tdoa-geolocation.git
cd kiwisdr-hf-tdoa-geolocation
bin/grgn setup          # sanal ortam, bağımlılıklar, kiwiclient, alıcı ve verici verileri
bin/grgn test           # gerileme testleri
bin/grgn serve          # arayüz → http://127.0.0.1:8765
```
İsteğe bağlı çözücüler: `multimon-ng`, `minimodem`. Python ≥ 3.11.

## Nasıl çalışır
1. Hedef çevresinde en fazla 6 KiwiSDR seçilir (GDOP, HF için 400–2600 km).
2. GPS zaman damgalı IQ 30–60 s eşzamanlı kaydedilir.
3. Varış anları çıkarılır: darbe kenarı türevi (zaman istasyonları) ya da AM zarfının GCC-PHAT'ı (ses).
4. Konum, yayın anı ve iyonosfer yüksekliği çok sekmeli ayna modeliyle çözülür; rakip minimumlar denetlenir; belirsizlik hesaplanır.
5. Öğrenilmiş alıcı gecikmeleri düzeltilir; belirsiz/kararsız sonuçlar işaretlenir.

## Kurallar ve etik
- **Ölçüm başına en fazla 6 KiwiSDR** (topluluk kuralı), aynı anda tek ölçüm, her alıcı en fazla 45 dakikada bir. Bunlar gönüllülerin cihazları.
- **Kişileri hedefleme yok**: yayıncılar, zaman istasyonları ve kamuya belgelenmiş istasyonlar içindir; özel kişiler veya amatör/korsan operatörler için değil.
  Kişisel mesaj çözücüleri (çağrı cihazı, arayan numara) bilerek yoktur.
- Yayınları dinlemek genel olarak serbesttir; özel haberleşmelerin *içeriğini* kaydetmek veya paylaşmak suç olabilir.

## Lisans
MIT — bkz. [LICENSE](LICENSE).
