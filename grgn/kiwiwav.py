"""KiwiSDR GNSS zaman damgalı IQ WAV okuyucu (kiwirecorder -m iq --kiwi-wav).
hcab14/TDoA proc_kiwi_iq_wav.m mantığının Python karşılığı."""
import struct
import numpy as np

def read_chunks(fn):
    with open(fn, 'rb') as f:
        b = f.read()
    assert b[:4] == b'RIFF' and b[8:12] == b'WAVE', 'WAV değil'
    pos, fs, blocks, cur = 12, None, [], None
    while pos + 8 <= len(b):
        cid, size = struct.unpack_from('<4sI', b, pos)
        pos += 8
        if cid == b'fmt ':
            fmt, nch, fs = struct.unpack_from('<HHI', b, pos)
            assert fmt == 1 and nch == 2, 'IQ (2 kanal) değil'
        elif cid == b'kiwi':
            last, _, sec, nsec = struct.unpack_from('<BBII', b, pos)
            cur = (last, sec, nsec)
        elif cid == b'data':
            n = size // 4
            a = np.frombuffer(b, '<i2', 2 * n, pos).astype(np.float32) / 32768.0
            if cur is not None:
                blocks.append((cur, a[0::2] + 1j * a[1::2]))
            cur = None
        pos += size + (size & 1)          # RIFF: tek uzunluklu parçadan sonra 1 dolgu baytı
    return fs, blocks

def load(fn, max_last=255):
    """Her örnek için GNSS zamanı (GPS haftası saniyesi) döndürür: t, z, fs, last_gpsfix."""
    fs_nom, blocks = read_chunks(fn)
    blocks = blocks[1:]  # ilk blok atlanır (Octave koduyla aynı)
    blocks = [bl for bl in blocks if bl[0][0] < max_last]
    if len(blocks) < 3:
        raise ValueError('yetersiz GNSS zaman damgalı blok')
    last = np.array([bl[0][0] for bl in blocks])
    ts = np.array([bl[0][1] + 1e-9 * bl[0][2] for bl in blocks])
    lens = np.array([len(bl[1]) for bl in blocks])
    start = np.concatenate([[0], np.cumsum(lens)[:-1]])  # blok başı örnek indeksi
    # "taze" zaman damgaları: last_gps_solution azaldığı yerler
    fresh = np.where(np.diff(last) < 0)[0] + 1
    if len(fresh) < 2:
        fresh = np.array([0, len(blocks) - 1])
    # aykırı değer: ardışık taze damgalar örnek sayısıyla >1 örnek uyuşmuyorsa at
    s, t = start[fresh].astype(float), ts[fresh]
    # sağlam ön eleme (multi-coherent-kiwisdr'daki LS fikri): t ≈ a + b·s + c·s² uydur, MAD'ın 5 katından sapanları at
    if len(s) >= 6:
        for _ in range(2):
            A = np.vstack([np.ones_like(s), s, s**2]).T
            coef, *_ = np.linalg.lstsq(A, t, rcond=None)
            res = t - A @ coef
            mad = np.median(np.abs(res - np.median(res))) + 1e-9
            ok_ = np.abs(res - np.median(res)) <= 5 * 1.4826 * mad + 2e-6
            if ok_.all() or ok_.sum() < 4: break
            s, t = s[ok_], t[ok_]
    fs_seg = np.diff(s) / np.diff(t)
    fs = float(np.median(fs_seg))
    ok = np.abs(np.diff(t) * fs - np.diff(s)) <= 1
    keep = np.concatenate([[True], ok]) & np.concatenate([ok, [True]])
    s, t = s[keep], t[keep]
    if len(s) < 2:
        raise ValueError('tutarlı zaman damgası yok')
    fs = float(np.median(np.diff(s) / np.diff(t)))
    z = np.concatenate([bl[1] for bl in blocks])
    idx = np.arange(len(z), dtype=float)
    # taze damgalar arasında doğrusal, dışında ekstrapolasyon (yerel fs ile)
    tt = np.interp(idx, s, t)
    tt[idx < s[0]] = t[0] + (idx[idx < s[0]] - s[0]) / fs
    tt[idx > s[-1]] = t[-1] + (idx[idx > s[-1]] - s[-1]) / fs
    return dict(t=tt, z=z, fs=fs, fs_nominal=fs_nom, last_gpsfix=int(last.max()), n_fresh=len(s))

def read_pos(fn):
    """gnss_pos/*.txt -> (ad, lat, lon)"""
    import re
    txt = open(fn).read()
    m = re.search(r"d\.(\w+)\s*=\s*struct\('coord',\s*\[([-\d.]+),\s*([-\d.]+)\]", txt)
    return m.group(1), float(m.group(2)), float(m.group(3))
