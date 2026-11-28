"""Sentetik KiwiSDR kayıtları: gerçek dosya biçiminde (RIFF + 'kiwi' GPS parçaları + IQ), bilinen vericiden
RWM tarzı 10 Hz darbeler; her alıcıya 1 ve 2 sekmeli yollar (ayna modeli), gürültü. Temiz klonda uçtan uca test için."""
import os, struct, json
import numpy as np
from grgn import hfloc, tdoa

FS = 12000

def write_kiwi_wav(path, z, t0_gpssec, fs=FS, junk_odd=False):
    """z: kompleks IQ (|z|≤1). 512 örneklik bloklar; her blok önünde 'kiwi' GPS parçası (son çözüm yaşı 0..9 s döner)."""
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 0) + b'WAVE')
        f.write(b'fmt ' + struct.pack('<IHHIIHH', 16, 1, 2, fs, fs * 4, 4, 16))
        if junk_odd:                                   # tek uzunluklu parça + dolgu baytı (RIFF kuralı)
            f.write(b'JUNK' + struct.pack('<I', 3) + b'abc' + b'\x00')
        n = len(z) // 512
        for k in range(n):
            t = t0_gpssec + k * 512 / fs
            sec = int(t); nsec = int(round((t - sec) * 1e9))
            f.write(b'kiwi' + struct.pack('<I', 10) + struct.pack('<BBII', k % 10, 0, sec, nsec))
            blk = z[k * 512:(k + 1) * 512]
            iq = np.empty(1024, '<i2'); iq[0::2] = np.round(blk.real * 32767); iq[1::2] = np.round(blk.imag * 32767)
            f.write(b'data' + struct.pack('<I', 2048) + iq.tobytes())

def make_run(d, tx=(54.0, 31.0), stations=None, h=250.0, secs=12, seed=1, junk_odd=False):
    """Kayıt dizini üret: her alıcı için *_iq.wav ve konum .txt. Dönüş: (stations, tx)."""
    rng = np.random.default_rng(seed)
    stations = stations or [('A_Helsinki', 60.17, 24.94), ('B_Warszawa', 52.23, 21.01), ('C_Berlin', 52.52, 13.40),
                            ('D_Stockholm', 59.33, 18.07), ('E_Bucharest', 44.43, 26.10), ('F_Oslo', 59.91, 10.75)]
    os.makedirs(d, exist_ok=True)
    t0 = 400000.0 + rng.uniform(0, 0.01)                # GPS hafta saniyesi; yayın 0.1 s sınırlarında
    n = int(secs * FS) // 512 * 512
    tt = t0 + np.arange(n) / FS
    for name, la, lo in stations:
        D = float(tdoa.gc_km(*tx, la, lo))
        n1 = 1
        while hfloc.elev_deg(D, h, n1) < 3: n1 += 1
        env = np.zeros(n)
        for m, amp in ((n1, 1.0), (n1 + 1, 0.45)):    # baskın yol + zayıf ikinci yol
            tau = hfloc.path_km(D, h, m) / tdoa.C
            ph = np.mod(tt - tau, 0.1)
            on = (ph < 0.02).astype(float)
            from scipy.signal import butter, sosfiltfilt
            on = sosfiltfilt(butter(2, 900, fs=FS, output='sos'), on)    # alıcı süzgecinin yükselme süresi
            env += amp * on
        noise = (rng.normal(0, 0.02, n) + 1j * rng.normal(0, 0.02, n))
        z = 0.4 * env * np.exp(1j * rng.uniform(0, 2 * np.pi)) + noise
        write_kiwi_wav(os.path.join(d, f'20260101T000000Z_9996000_{name}_iq.wav'), z, t0, junk_odd=junk_odd)
        open(os.path.join(d, f'{name}.txt'), 'w').write(f"d.{name} = struct('coord', [{la:.6f},{lo:.6f}], 'host', 'synthetic', 'port', 0);\n")
    return stations, tx
