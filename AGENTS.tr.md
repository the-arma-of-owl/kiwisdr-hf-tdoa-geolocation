# AGENTS.md — GRGN (Küresel RF Konumlama)

Bu dosya, bu repoyla çalışan yapay zekâ agent'ları için yazıldı. İnsanlar için de geçerli.

## Ne yapar
Halka açık **KiwiSDR** alıcılarının GPS zaman damgalı IQ kayıtlarıyla HF (kısa dalga) vericilerinin yerini
**TDoA** (varış zamanı farkı) ile bulur. İyonosfer (gök dalgası, çok sekmeli yollar) modellenir; sonuçlar
konumu bilinen vericilerle sürekli doğrulanır ve her sonuç **hata + %95 güven alanı** ile verilir.

## İlk açılışta (agent kontrol listesi)
1. `bin/grgn doctor` — bağımlılıklar, veri tazeliği, yukarı akış güncellikleri (vendor depoları, PyPI, KiwiSDR referans listesi).
   Uyarı varsa `bin/grgn doctor --fix` (verileri yeniler). Paket yükseltmesi yalnız `--upgrade` ile; sonra mutlaka `bin/grgn test` ve `bin/grgn bench`.
2. `bin/grgn test` — gerileme testleri (hepsi GEÇMELİ).
3. Kod değiştireceksen: önce `bin/grgn bench --tag once`, değişiklikten sonra `--tag sonra`. **Kıyasta kötüleştiren değişiklik varsayılan olarak açılmaz** (bkz. Hampel ve TID örnekleri aşağıda).
4. MCP: `.mcp.json` hazır → araçlar: `doctor, onair, validate, locate, runs, run_result, validation_summary, benchmark`.

## Komutlar (`bin/grgn`)
| komut | iş |
|---|---|
| `doctor [--fix --tests --upgrade --json]` | sağlık + güncellik |
| `serve` | arayüz: http://127.0.0.1:8765 (CesiumJS 3B küre) |
| `mcp` | MCP sunucusu (stdio) |
| `test` / `bench` | gerileme testleri / bilinen kayıtlarla kıyas |
| `validate --name N --khz F --lat A --lon B --tx T` | bilinen verici: 6 Kiwi seç, 60 s kaydet, çöz, `data/validation.jsonl`'a yaz |
| `locate --name N --khz F --lat A --lon B` | bilinmeyen verici (A,B yalnız alıcı seçimi için yaklaşık bölge) |
| `onair [kHz]` | şu an yayındaki konumu bilinen vericiler |
| `campaign --until HH:MM --every M` | otomatik doğrulama kampanyası |
| `dcfcal` | DCF77 yer dalgasıyla alıcı gecikmesi kalibrasyonu |

Python: PyIRI/MCP gerektiren her şey `.venv/bin/python` ile; betikler `-I` (izole) modda çalışır.

## Mimari (`grgn/`)
| modül | görev |
|---|---|
| `kiwiwav.py` | Kiwi IQ WAV okuyucu; her örneğe GPS zamanı (sağlam damga elemesi) |
| `record.py` | istasyon başına ayrı `kiwirecorder` süreci, sınırlı yeniden deneme; kayıt anındaki iyonosferi saklar |
| `select.py` | alıcı seçimi: **GDOP** (beklenen konum hatasını küçültür), GPS sağlığı, sürüm, dinlenme süresi, kalite sicili |
| `pulse.py`, `hfloc.py` | darbeli sinyaller (RWM, WWV): katlama + ön kenar türevi → çok-yollu varış anları; **çok-yollu çözücü** (ayna modeli, alıcı başına sekme sayısı, h ön bilgisi, çok başlangıç + ayna/rakip kontrolü, jackknife belirsizliği, ısı haritası) |
| `audiotdoa.py` | AM ses (konuşma/müzik/buzz): zarf → GCC-PHAT; **tüm çiftler ortak WLS** (mlat-ng fikri) |
| `bias.py` | alıcıya özgü sabit gecikme: doğrulama artıklarından **Kalman** takibi (DCF77 yer dalgası ölçümleri yüksek güvenle) |
| `iono.py`, `globaliono.py` | canlı iyonosondalar (GIRO/KC2G), NOAA; **PyIRI + asimilasyon** küresel iyonosfer; h ön bilgisi |
| `ionoprof.py` | elektron yoğunluğu profili, Breit–Tuve sanal yükseklik, ışın tablosu (deneysel; kıyasta aynadan kötü) |
| `transmitters.py` | EiBi çizelgesi + saha koordinatları; KiwiSDR `refs.cjson` ile hassaslaştırma |
| `receivers.py`, `kiwimeta.py` | alıcı dizinleri (6 kaynak, 30 dk'da bir) ve Kiwi meta (sürüm, mod, GPS sağlığı) |
| `stability.py` | ölçüm kararsızlığı bayrağı (yalnız bilgi) |
| `doctor.py`, `mcp_server.py` | sağlık/güncellik, MCP araçları |
| `ui/` | Flask + CesiumJS arayüz (tasarım dili: america.gov, açık/beyaz; neon/cyan yok) |

Veri: `data/` (kayıtlar, `validation.jsonl`, `residuals.jsonl`, `station_quality.json`, `campaign.log`),
`data_receivers/`, `data_tx/`, `data_iono/archive/`. `data*` ve `vendor/` git'e girmez.

## KURALLAR (pazarlık konusu değil)
- **Ölçüm başına en fazla 6 KiwiSDR** (KiwiSDR topluluğunun tek-IP kuralı). Aynı anda tek ölçüm (`data/.measure.lock`).
  Bir Kiwi en fazla 45 dakikada bir kullanılır (`select.REST_S`). Yeniden bağlanma döngüsüne giren kayıt hemen durdurulur.
- **Kişileri hedefleme yok:** korsan/amatör/özel kişilerin vericilerini konumlama. Yayıncılar, zaman istasyonları,
  kamuya açık referanslar ve konumu topluluk tarafından yayımlanmış istasyonlar (ör. UVB-76) çalışma kapsamında.
- websdr.org listesi izinsiz otomatik kullanıma kapalı — çekme.
- Alıcı tekil istasyonlarına dizin dışında sorgu/probe yok; dizinlere yenileme başına tek istek.
- Sonuçları dürüst raporla: hata, %95 güven alanı, "belirsiz" (rakip çözüm) ve "kararsız" bayrakları ile.
- Git: commit'lere AI imzası ekleme; kullanıcı istemeden push yok.

## Bulgular (kanıtlanmış; değiştirmeden önce oku)
- HF'de alıcılar vericiden ~400–2600 km olmalı; yakın alıcılarda dik yansıma konum hassasiyetini ~3× düşürür.
- Zaman istasyonlarında darbe kenarı saniye/0.1 s başından sonraki 0–30 ms'de aranır (WWV tik: 1000 Hz ton).
- Basit ayna modeli + iyonosonda h ön bilgisi, PyIRI profilli ışın izlemeden iyi (kıyas: RWM 17.5 vs 60.8 µs RMS).
- KiwiSDR işleme gecikmesi (28.9 ms) tüm Kiwi'lerde ortak; alıcılar arası farklar GPS çözüm sıklığı / sürüm / mod kaynaklı olabilir → DCF77 kalibrasyonu.
- Web-888 zaman damgası saniyede bir ve ~0.6 ms oynak → hassas TDoA'ya uygun değil (1 örnek).
- Kıyasta zararlı çıkan, **kapalı** tutulan: Hampel titreşim filtresi (`pulse.HAMPEL`, `audiotdoa.HAMPEL`), kararsızlık σ büyütmesi (`stability.apply(inflate=False)`).
- 5 alıcıyla 4 bilinmeyen (enlem, boylam, T0, h) neredeyse tam belirsiz → h ön bilgisi şart; rakip çözüm kontrolü bunu yakalar.

## Tipik iş akışı (agent)
```
bin/grgn doctor --fix            # her şey güncel mi
bin/grgn test                    # temel doğru mu
bin/grgn onair 9996              # ölçülebilir hedef var mı
bin/grgn validate --name rwm --khz 9996 --lat 56.7333 --lon 37.6633 --tx "RWM, Taldom"
# arayüz: bin/grgn serve → "Doğrulama" paneli istatistikleri
```

## Dinleme katmanı ve çözücüler
- Arayüz: "Dinle" (üst çubuk) → frekans + mod (AM/USB/LSB/CW) + alıcı (haritada bölgeye tıkla ya da verici panelinden "Dinle").
  Tek Kiwi bağlantısı (normal bir dinleyici kadar yük); alıcı 12 s ses vermezse sıradakine geçer; en fazla 30 dk.
- Çözücüler (`grgn/live.py` → `DECODERS`, **beyaz liste**): Mors (multimon-ng, en güçlü tona kilitli ±50 Hz filtre), RTTY 45.45 Bd
  (minimodem, otomatik taşıyıcı), APRS/AFSK1200, EAS/SAME, DTMF. Çağrı cihazı (POCSAG/FLEX/GSC), arayan numara (CLIPFSK) gibi
  kişilere ait mesaj çözücüleri **bilerek yok** — ekleme.
- Kayıt: "● Kaydet" → `data/audio/*.wav`; kayıtlar arayüzde dinlenir, indirilir, sonradan çözücüden geçirilebilir.
- Yasal not: yayın/zaman istasyonu/işaret yayınlarını dinlemek ve kaydetmek genel olarak serbest; özel haberleşmelerin
  içeriğini kaydetme/paylaşma (haberleşmenin gizliliği) — sistem bunu hedeflemez.
- MCP: `listen_decode(khz, mode, decoders, lat/lon|host, seconds, record)`.
