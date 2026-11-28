"""AM ses (konuşma/müzik/buzz) için alıcı başına aday varış anları: zarf → bant geçiren → GCC-PHAT (referansa göre).
Çıktı hfloc.solve ile uyumlu: [dict(name, lat, lon, peaks=[{t,w}])] (t: referansa göre gecikme, s)."""
import numpy as np
from scipy import signal
from . import tdoa

FS = 12000.0
HAMPEL = False

def hampel(a, k=31, n_sigma=6.0):
    """Paket kaynaklı tekil sıçramaları yerel medyanla değiştir (multi-coherent-kiwisdr glitch filtresi fikri)."""
    from scipy.ndimage import median_filter
    med = median_filter(a, size=k, mode='nearest')
    mad = median_filter(np.abs(a - med), size=k, mode='nearest') * 1.4826 + 1e-12
    bad = np.abs(a - med) > n_sigma * mad
    out = a.copy(); out[bad] = med[bad]
    return out

def audio(d, band=(200.0, 3000.0), lp=4500.0):
    z, fs = d['z'], d['fs']
    sos = signal.butter(6, min(lp, 0.45 * fs), 'lowpass', fs=fs, output='sos')
    a = np.abs(signal.sosfiltfilt(sos, z))
    if HAMPEL: a = hampel(a)            # varsayılan kapalı (kıyasta fayda yok)
    sos2 = signal.butter(4, band, 'bandpass', fs=fs, output='sos')
    return signal.sosfiltfilt(sos2, a - a.mean())

def common_grid(data):
    t0 = max(x['t'][0] for x in data) + 0.1; t1 = min(x['t'][-1] for x in data) - 0.1
    return np.arange(t0, t1, 1 / FS)

def snr_audio(x):
    """ses gücü / taşıyıcı kenarındaki gürültü kabaca: bant içi güç / 3.5-4.5 kHz bant gücü"""
    f, P = signal.welch(x, FS, nperseg=4096)
    sig = P[(f > 300) & (f < 2500)].mean(); noi = P[(f > 3600) & (f < 4400)].mean() + 1e-20
    return float(10 * np.log10(sig / noi))

def gcc_phat(x, y, maxlag, nwin=2.0):
    """Pencereli (Welch) GCC-PHAT: x ile y'nin çapraz spektrumunu ortalayıp beyazlat. Dönüş: (lags[s], r)"""
    n = int(nwin * FS); nf = 1 << int(np.ceil(np.log2(2 * n)))
    acc = np.zeros(nf // 2 + 1, complex)
    w = np.hanning(n)
    for s in range(0, min(len(x), len(y)) - n, n // 2):
        X = np.fft.rfft(x[s:s + n] * w, nf); Y = np.fft.rfft(y[s:s + n] * w, nf)
        acc += X * np.conj(Y)
    G = acc / (np.abs(acc) + 1e-12)
    f = np.fft.rfftfreq(nf, 1 / FS); G[(f < 200) | (f > 3000)] = 0
    r = np.fft.irfft(G, nf); r = np.r_[r[-nf // 2:], r[:nf // 2]]
    lags = (np.arange(nf) - nf // 2) / FS
    m = np.abs(lags) <= maxlag
    # 8x üst örnekleme (alt-örnek tepe)
    rr = signal.resample(r[m], m.sum() * 8); ll = np.linspace(lags[m][0], lags[m][-1] + (lags[1] - lags[0]) * (7 / 8), len(rr))
    return ll, rr

def candidates(st, data, rel=0.35, maxpk=4):
    """st: [(lat,lon,name)], data: kiwiwav.load çıktıları. Referans = en yüksek ses SNR'li alıcı."""
    g = common_grid(data)
    X = [np.interp(g, x['t'], audio(x)) for x in data]
    snr = [snr_audio(x) for x in X]
    r = int(np.argmax(snr))
    out = []
    for i, ((la, lo, nm), x) in enumerate(zip(st, X)):
        if i == r:
            out.append(dict(name=nm, lat=la, lon=lo, peaks=[dict(t=0.0, w=1.0)], snr=snr[i], ref=True)); continue
        base = float(tdoa.gc_km(la, lo, st[r][0], st[r][1])) / tdoa.C + 4e-3   # fiziksel sınır + çok yol payı
        ll, rr = gcc_phat(x, X[r], base)
        pk, pr = signal.find_peaks(rr, height=rel * rr.max(), distance=int(0.2e-3 * FS * 8))
        pk = sorted(pk, key=lambda k: -rr[k])[:maxpk]
        noise = np.median(np.abs(rr)) + 1e-12
        out.append(dict(name=nm, lat=la, lon=lo, snr=snr[i], q=float(rr.max() / noise),
                        peaks=sorted([dict(t=float(ll[k]), w=float(rr[k] / rr.max())) for k in pk], key=lambda p: p['t'])))
    return out, r

# ---- mlat-ng fikri: tüm çiftler birlikte (ağırlıklı en küçük kareler + Huber yeniden ağırlıklandırma) ----
def joint_times(st, X, r, rel=0.35):
    """X: ortak ızgaradaki ses dizileri. Her çift (i,j) için ana GCC tepesi τ_ij ≈ t_i − t_j ve kalite q_ij.
    min Σ w_ij (t_i − t_j − τ_ij)²,  t_r = 0. Dönüş: t (s), çift artıkları."""
    n = len(X); rows, rhs, w = [], [], []
    for i in range(n):
        for j in range(i + 1, n):
            base = float(tdoa.gc_km(st[i][0], st[i][1], st[j][0], st[j][1])) / tdoa.C + 4e-3
            ll, rr = gcc_phat(X[i], X[j], base)
            k = int(np.argmax(rr)); q = rr[k] / (np.median(np.abs(rr)) + 1e-12)
            a = np.zeros(n); a[i], a[j] = 1, -1
            rows.append(a); rhs.append(ll[k]); w.append(q)
    A = np.array(rows); b = np.array(rhs); w = np.array(w, float)
    keep = [k for k in range(n) if k != r]
    A_ = A[:, keep]
    ww = w.copy()
    for _ in range(6):                                  # IRLS (Huber, δ=40 µs)
        W = np.sqrt(ww)[:, None]
        t_, *_ = np.linalg.lstsq(A_ * W, b * W[:, 0], rcond=None)
        res = b - A_ @ t_
        ww = w * np.minimum(1.0, 40e-6 / (np.abs(res) + 1e-12))
    t = np.zeros(n); t[keep] = t_
    return t, res

def candidates_joint(st, data, rel=0.35, maxpk=4):
    """Referans-göreli aday tepeler + tüm çiftlerden ortak çözülen ana varış anı (ilk aday, w=1)."""
    cand, r = candidates(st, data, rel=rel, maxpk=maxpk)
    g = common_grid(data)
    X = [np.interp(g, x['t'], audio(x)) for x in data]
    t, res = joint_times(st, X, r)
    for i, c in enumerate(cand):
        if c.get('ref'): continue
        others = [p for p in c['peaks'] if abs(p['t'] - t[i]) > 0.15e-3]
        c['peaks'] = sorted([dict(t=float(t[i]), w=1.0)] + [dict(t=p['t'], w=0.8 * p['w']) for p in others], key=lambda p: p['t'])
        c['joint_t'] = float(t[i])
    return cand, r, res
