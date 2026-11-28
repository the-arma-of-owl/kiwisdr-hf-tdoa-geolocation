"""Darbeli zaman sinyalleri (RWM vb.) için katlama + ön kenar varış zamanı (TOA) ölçümü."""
import numpy as np
from scipy import signal
HAMPEL = False

def tone_power(d, f0=1000.0, bw=150.0, lp=4500.0):
    """AM sesindeki f0 tonunun anlık gücü (WWV/WWVH saniye tiki gibi ton darbeleri için)."""
    z, fs = d['z'], d['fs']
    sos = signal.butter(6, min(lp, 0.45 * fs), 'lowpass', fs=fs, output='sos')
    a = np.abs(signal.sosfiltfilt(sos, z)); a = a - a.mean()
    sb = signal.butter(4, [f0 - bw, f0 + bw], 'bandpass', fs=fs, output='sos')
    return np.abs(signal.hilbert(signal.sosfiltfilt(sb, a)))

def fold_profile(d, period=0.1, nb=2000, lp=1500.0, tone=None):
    z, fs = d['z'], d['fs']
    if tone:
        a = tone_power(d, tone)
    else:
        sos = signal.butter(4, lp, 'lowpass', fs=fs, output='sos')
        a = np.abs(signal.sosfiltfilt(sos, z))
    if HAMPEL:                                   # varsayılan kapalı: kıyasta darbe kenarlarını bozdu
        from .audiotdoa import hampel
        a = hampel(a, k=15, n_sigma=8.0)
    ph = np.mod(d['t'], period)
    b = np.minimum((ph / period * nb).astype(int), nb - 1)
    prof = np.bincount(b, weights=a, minlength=nb) / np.maximum(np.bincount(b, minlength=nb), 1)
    return prof, a, b

def leading_edge(prof, period=0.1, frac=0.5, smooth=5, search=None):
    """search=(t0,t1): kenarı yalnızca bu faz aralığında ara (zaman istasyonları: yayın UTC saniye/0.1 s başında)."""
    nb = len(prof)
    p = np.convolve(np.r_[prof[-smooth:], prof, prof[:smooth]], np.ones(smooth) / smooth, 'same')[smooth:-smooth]
    lo, hi = np.percentile(p, 10), np.percentile(p, 97)
    q = (p - lo) / (hi - lo + 1e-12)
    snr = (hi - lo) / (np.std(p[q < 0.2]) + 1e-12)
    if search is not None:
        k0, k1 = int(search[0] / period * nb), int(search[1] / period * nb)
        w = p[k0:k1]
        if len(w) < 5: return None, 0.0, None
        # pencere içinde: taban = pencere başı öncesi (son %5 periyot), tepe = pencere maksimumu
        pre = np.r_[p[-nb // 20:], p[:max(k0, 1)]] if k0 < nb // 20 else p[k0 - nb // 20:k0]
        lo, hi = np.median(pre), w.max()
        q = (p - lo) / (hi - lo + 1e-12)
        snr = (hi - lo) / (np.std(pre) + 1e-12)
        ups = [k for k in range(max(k0, 1), k1) if q[k - 1] < frac <= q[k]]
    else:
        ups = [k for k in range(nb) if q[k - 1] < frac <= q[k]]
    if not ups: return None, snr, q
    # en güçlü yükselişi seç (öncesi en sessiz olan)
    k = ups[0] if search is not None else max(ups, key=lambda k: q[(k + nb // 10) % nb] - q[(k - nb // 20) % nb])
    x0, x1 = q[k - 1], q[k]
    kk = k - 1 + (frac - x0) / (x1 - x0 + 1e-12)   # doğrusal alt-bin enterpolasyon
    return (kk % nb) * period / nb, snr, q

def toa(d, period=0.1, frac=0.5, boot=20, rng=np.random.default_rng(0)):
    """Darbe ön kenarının periyot içindeki konumu [s] + bootstrap belirsizliği."""
    nb = 2000
    prof, a, b = fold_profile(d, period, nb)
    t0, snr, q = leading_edge(prof, period, frac)
    if t0 is None: return None
    # 1 s'lik bloklarla bootstrap
    n = len(a); blk = int(d['fs']); idx = np.arange(0, n - blk, blk)
    vals = []
    for _ in range(boot):
        sel = np.concatenate([np.arange(s, s + blk) for s in rng.choice(idx, len(idx))])
        pr = np.bincount(b[sel], weights=a[sel], minlength=nb) / np.maximum(np.bincount(b[sel], minlength=nb), 1)
        t, _, _ = leading_edge(pr, period, frac)
        if t is not None:
            dt = (t - t0 + period / 2) % period - period / 2
            vals.append(dt)
    sig = float(np.std(vals)) if vals else 1e-3
    return dict(t=float(t0), sigma=max(sig, 5e-6), snr=float(snr))

# ---- Düzensiz patlamalar (UVB-76 "buzz" gibi): olay-eşzamanlı ortalama ----
def burst_onsets(d, lp=1500.0, min_gap=0.4, thr=0.5):
    """Zarfın yükselen kenarlarından patlama başlangıçlarının GPS zamanları."""
    z, fs = d['z'], d['fs']
    sos = signal.butter(4, lp, 'lowpass', fs=fs, output='sos')
    a = np.abs(signal.sosfiltfilt(sos, z))
    m = int(fs * 0.02); e = np.convolve(a, np.ones(m) / m, 'same')
    lo, hi = np.percentile(e, 15), np.percentile(e, 90)
    q = (e - lo) / (hi - lo + 1e-12)
    up = np.where((q[:-1] < thr) & (q[1:] >= thr))[0]
    out, last = [], -1e9
    for k in up:
        t = d['t'][k]
        # öncesi gerçekten sessiz mi (0.2 s)
        pre = q[max(0, k - int(0.2 * fs)):k]
        if t - last > min_gap and len(pre) and np.median(pre) < 0.25:
            out.append(t); last = t
    return np.array(out), a

def event_profile(d, events, win=(-0.015, 0.025), nb=1600, lp=1500.0):
    """Verilen GPS anlarının çevresinde zarfı ortala → döngüsel olmayan kenar profili (zaman ekseni win)."""
    z, fs = d['z'], d['fs']
    sos = signal.butter(4, lp, 'lowpass', fs=fs, output='sos')
    a = np.abs(signal.sosfiltfilt(sos, z))
    grid = np.linspace(win[0], win[1], nb)
    acc = np.zeros(nb); n = 0
    for te in events:
        tt = te + grid
        if tt[0] < d['t'][0] or tt[-1] > d['t'][-1]: continue
        seg = np.interp(tt, d['t'], a)
        base = np.median(seg[:nb // 6]); top = np.percentile(seg, 95)
        if top - base <= 0: continue
        acc += (seg - base) / (top - base); n += 1
    return (acc / max(n, 1)), grid, n
