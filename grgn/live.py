"""Canlı dinleme oturumu: tek KiwiSDR bağlantısından ses (kiwirecorder --nc --nc-wav) →
tarayıcı akışı + isteğe bağlı WAV kaydı + çözücüler (beyaz liste) + ton analizi.
Aynı anda tek oturum (tek Kiwi bağlantısı = sıradan bir dinleyicinin yükü). En fazla 30 dk."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import os, sys, time, wave, queue, struct, threading, subprocess, datetime, collections
import numpy as np

ROOT = (_R + '')
KR = os.path.join(ROOT, 'vendor', 'kiwiclient', 'kiwirecorder.py')
AUDIO_DIR = os.path.join(ROOT, 'data', 'audio')
MAX_S = 30 * 60

# Beyaz liste: amatör / yayın / kamu uyarısı. Çağrı cihazı (POCSAG/FLEX/GSC) ve arayan numara (CLIPFSK) gibi
# kişilere ait özel mesaj çözücüleri bilerek YOK.
DECODERS = {
    'cw':   dict(label='Mors (CW)',           cmd=['multimon-ng', '-q', '-t', 'raw', '-a', 'MORSE_CW', '-'], rate=22050, fmt='raw'),
    'rtty': dict(label='RTTY 45.45 Bd (otomatik taşıyıcı)', cmd=['minimodem', '--rx', '-a', '-q', 'rtty', '-f', '/dev/stdin'], rate=12000, fmt='wav'),
    'aprs': dict(label='APRS / AFSK1200',     cmd=['multimon-ng', '-q', '-A', '-t', 'raw', '-a', 'AFSK1200', '-'], rate=22050, fmt='raw'),
    'eas':  dict(label='EAS/SAME kamu uyarısı', cmd=['multimon-ng', '-q', '-t', 'raw', '-a', 'EAS', '-'], rate=22050, fmt='raw'),
    'dtmf': dict(label='DTMF',                cmd=['multimon-ng', '-q', '-t', 'raw', '-a', 'DTMF', '-'], rate=22050, fmt='raw'),
}

def _wav_header(rate, ch=1, bits=16):
    big = 0x7FFFFFF0
    return (b'RIFF' + struct.pack('<I', big) + b'WAVE' + b'fmt ' + struct.pack('<IHHIIHH', 16, 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits)
            + b'data' + struct.pack('<I', big))

def _resample(x, fs_in, fs_out):
    from scipy.signal import resample_poly
    from fractions import Fraction
    fr = Fraction(int(round(fs_out)), int(round(fs_in))).limit_denominator(1000)
    return resample_poly(x, fr.numerator, fr.denominator)

class Decoder:
    def __init__(self, key, fs_in, sink):
        self.key, self.cfg, self.fs_in, self.sink = key, DECODERS[key], fs_in, sink
        self.tone = None; self._sos = None; self._zi = None     # CW: en güçlü tona kilitlenen dar bant filtresi
        self.p = subprocess.Popen(self.cfg['cmd'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        if self.cfg['fmt'] == 'wav': self.p.stdin.write(_wav_header(self.cfg['rate']))
        threading.Thread(target=self._read, daemon=True).start()
    def _read(self):
        buf = b''
        while True:
            ch = self.p.stdout.read(1)
            if not ch: break
            if ch in (b'\n', b'\r'):
                if buf.strip(): self.sink(self.key, buf.decode('utf-8', 'replace').strip()); buf = b''
            else:
                buf += ch
                if self.key in ('cw', 'rtty') and len(buf) >= 1:          # karakter karakter akan çözücüler
                    self.sink(self.key, buf.decode('utf-8', 'replace'), partial=True); buf = b''
    def set_tone(self, hz):
        """CW için ±50 Hz bant geçiren filtreyi en güçlü tona kilitle (ton 30 Hz'den fazla kaydıysa yeniden kur)."""
        if self.key != 'cw' or hz is None: return
        if self.tone is None or abs(hz - self.tone) > 30:
            from scipy.signal import butter, sosfilt_zi
            self.tone = hz
            self._sos = butter(4, [max(hz - 50, 50), hz + 50], 'bandpass', fs=self.fs_in, output='sos')
            self._zi = sosfilt_zi(self._sos) * 0
    def feed(self, x_float):
        try:
            if self._sos is not None:
                from scipy.signal import sosfilt
                x_float, self._zi = sosfilt(self._sos, x_float, zi=self._zi)
                x_float = x_float * 4.0
            y = _resample(x_float, self.fs_in, self.cfg['rate']) if abs(self.fs_in - self.cfg['rate']) > 1 else x_float
            self.p.stdin.write((np.clip(y, -1, 1) * 32767).astype('<i2').tobytes())
        except (BrokenPipeError, ValueError, OSError):
            pass
    def close(self):
        try: self.p.stdin.close()
        except Exception: pass
        try: self.p.terminate()
        except Exception: pass

class LiveSession:
    def __init__(self):
        self.lock = threading.Lock(); self.proc = None; self.active = False
        self.listeners = []; self.decoders = {}; self.rec = None; self.rec_path = None
        self.text = collections.deque(maxlen=400); self.tones = []; self.fs = 12000; self.info = {}
        self.started = 0
        self.gen = 0            # oturum kuşağı: eski iş parçacıkları yeni oturumun durumuna dokunamaz

    # ---- yaşam döngüsü ----
    def start(self, host, port, khz, mode='am', name='', fallbacks=None):
        """fallbacks: [(host, port, name)] — ilk alıcı 12 s içinde ses göndermezse sıradakine geç (en fazla 3)."""
        self.stop()
        self.fallbacks = list(fallbacks or [])[:2]
        lp, hp = {'cw': (300, 800), 'usb': (300, 3000), 'lsb': (-3000, -300), 'am': (-5000, 5000)}.get(mode, (-5000, 5000))
        self._lp, self._hp = lp, hp
        cmd = [sys.executable, KR, '-s', host, '-p', str(port), '-f', str(khz), '-m', mode, '-L', str(lp), '-H', str(hp),
               '--nc', '--nc-wav', '-u', 'grgn-listen', '--quiet', '--connect-retries=2', '--connect-timeout=5', '--busy-retries=1']
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open((_R + '/data/live_kiwirecorder.log'), 'ab'), bufsize=0)
        self.gen += 1
        self.active = True; self.started = time.time(); self.text.clear(); self.tones = []
        self.info = dict(host=host, port=port, khz=khz, mode=mode, name=name)
        threading.Thread(target=self._pump, args=(self.gen, self.proc), daemon=True).start()
        return self.info

    def stop(self):
        self.gen += 1
        self.active = False
        if self.proc:
            try: self.proc.terminate()
            except Exception: pass
            self.proc = None
        for d in list(self.decoders.values()): d.close()
        self.decoders = {}
        self.record(False)
        for q in self.listeners: q.put(None)
        self.listeners = []

    # ---- veri hattı ----
    def _pump(self, my_gen=None, proc=None):
        import select as _sel
        my_gen = self.gen if my_gen is None else my_gen
        proc = proc or self.proc
        f = proc.stdout
        ready, _, _ = _sel.select([f], [], [], 12)
        hdr = f.read(44) if ready else b''
        if my_gen != self.gen:                       # bu arada yeni oturum başladı/durduruldu → sessizce çık
            try: proc.terminate()
            except Exception: pass
            return
        if len(hdr) < 44:
            self.text.append(('sistem', f"{self.info.get('name') or self.info['host']}: ses gelmedi (meşgul/erişilemez)"))
            try:
                sys.path.insert(0, ROOT); from grgn import select as _s; _s.update_quality({f"{self.info['host']}:{self.info['port']}": 'bad'})
            except Exception: pass
            try: self.proc.terminate()
            except Exception: pass
            if self.fallbacks:
                h, p, n = self.fallbacks.pop(0); keep = self.fallbacks; dec = list(self.decoders)
                self.text.append(('sistem', f'sıradaki alıcı deneniyor: {n or h}'))
                info = dict(self.info)
                cmd = [sys.executable, KR, '-s', h, '-p', str(p), '-f', str(info['khz']), '-m', info['mode'], '-L', str(self._lp), '-H', str(self._hp),
                       '--nc', '--nc-wav', '-u', 'grgn-listen', '--quiet', '--connect-retries=2', '--connect-timeout=5', '--busy-retries=1']
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open((_R + '/data/live_kiwirecorder.log'), 'ab'), bufsize=0)
                self.info.update(host=h, port=p, name=n); self.fallbacks = keep
                return self._pump(my_gen, self.proc)
            self.active = False; self.text.append(('sistem', 'bağlantı kurulamadı')); return
        try: self.fs = struct.unpack('<I', hdr[24:28])[0] or 12000
        except Exception: self.fs = 12000
        self.text.append(('sistem', f"bağlandı: {self.info.get('name') or self.info['host']} · {self.info['khz']} kHz {self.info['mode'].upper()} · {self.fs} Hz"))
        win = np.zeros(0)
        while self.active and my_gen == self.gen:
            raw = f.read(4096)
            if not raw: break
            if time.time() - self.started > MAX_S:
                self.text.append(('sistem', '30 dakika sınırı — oturum kapatıldı')); break
            for q in list(self.listeners):
                try: q.put_nowait(raw)
                except queue.Full:                       # okumayan (kapanmış) dinleyiciyi bırak — hattı kilitlemesin
                    try: self.listeners.remove(q)
                    except ValueError: pass
            x = np.frombuffer(raw[: len(raw) // 2 * 2], '<i2').astype(np.float32) / 32768.0
            with self.lock:
                if self.rec: self.rec.writeframes(raw[: len(raw) // 2 * 2])
                for d in list(self.decoders.values()): d.feed(x)
            win = np.r_[win, x][-int(self.fs):]
            if len(win) >= self.fs * 0.9 and int(time.time() * 2) % 2 == 0: self._tones(win)
        if my_gen != self.gen:                       # yeni oturum varsa onun durumuna dokunma
            try: proc.terminate()
            except Exception: pass
            return
        self.active = False
        try: proc.terminate()
        except Exception: pass
        for q in list(self.listeners):
            try: q.put_nowait(None)
            except queue.Full: pass

    def _tones(self, x):
        F = np.abs(np.fft.rfft(x * np.hanning(len(x)))); fr = np.fft.rfftfreq(len(x), 1 / self.fs)
        m = (fr > 150) & (fr < min(4000, self.fs / 2 - 100)); F, fr = F[m], fr[m]
        if not len(F): return
        base = np.median(F) + 1e-9; idx = np.argsort(F)[::-1]; out = []
        for k in idx:
            if all(abs(fr[k] - o[0]) > 40 for o in out): out.append((float(fr[k]), float(20 * np.log10(F[k] / base))))
            if len(out) == 3: break
        self.tones = [dict(hz=round(h), snr_db=round(s, 1)) for h, s in out]
        cw = [h for h, s_ in out if 300 <= h <= 1200 and s_ > 10]
        if cw and 'cw' in self.decoders: self.decoders['cw'].set_tone(cw[0])

    def _sink(self, key, line, partial=False):
        import re as _re
        line = _re.sub(r'<ERR_\d+>', '·', line)
        if partial and self.text and self.text[-1][0] == key and not self.text[-1][1].endswith('\n'):
            k, t = self.text[-1]; self.text[-1] = (k, t + line)
        else:
            self.text.append((key, line))

    # ---- denetim ----
    def set_decoder(self, key, on):
        with self.lock:
            if on and key in DECODERS and key not in self.decoders:
                self.decoders[key] = Decoder(key, self.fs, self._sink)
                self.text.append(('sistem', f"çözücü açıldı: {DECODERS[key]['label']}"))
            elif not on and key in self.decoders:
                self.decoders.pop(key).close(); self.text.append(('sistem', f"çözücü kapandı: {DECODERS[key]['label']}"))

    def record(self, on):
        with self.lock:
            if on and not self.rec and self.active:
                os.makedirs(AUDIO_DIR, exist_ok=True)
                ts = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
                self.rec_path = os.path.join(AUDIO_DIR, f"{ts}_{self.info['khz']:g}kHz_{self.info['mode']}_{self.info['host'].split('.')[0]}.wav")
                self.rec = wave.open(self.rec_path, 'wb'); self.rec.setnchannels(1); self.rec.setsampwidth(2); self.rec.setframerate(int(self.fs))
                self.text.append(('sistem', f'kayıt başladı: {os.path.basename(self.rec_path)}'))
            elif not on and self.rec:
                self.rec.close(); self.rec = None
                self.text.append(('sistem', f'kayıt bitti: {os.path.basename(self.rec_path)}'))

    def listen_queue(self):
        q = queue.Queue(maxsize=400); self.listeners.append(q); return q

    def status(self):
        return dict(active=self.active, info=self.info, fs=self.fs, elapsed=round(time.time() - self.started) if self.active else 0,
                    decoders=list(self.decoders), recording=os.path.basename(self.rec_path) if self.rec else None,
                    tones=self.tones, text=[dict(k=k, t=__import__('re').sub(r'<ERR_\d+>', '·', t)) for k, t in list(self.text)[-120:]],
                    available={k: v['label'] for k, v in DECODERS.items()})

def decode_file(wav_path, key, fs_hint=None):
    """Kayıtlı (dinleme) WAV dosyasını çözücüden geçir; çıktı satırları."""
    import wave as _w
    w = _w.open(wav_path); fs = w.getframerate(); x = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(np.float32) / 32768; w.close()
    out = []
    d = Decoder(key, fs, lambda k, t, partial=False: out.append(t))
    for i in range(0, len(x), 8192): d.feed(x[i:i + 8192])
    d.p.stdin.close(); d.p.wait(timeout=60); time.sleep(0.3)
    return ''.join(out) if key in ('cw', 'rtty') else '\n'.join(out)

SESSION = LiveSession()
