"""Çapraz korelasyonla TDoA ölçümü ve küre üzerinde multilaterasyon."""
import numpy as np
from scipy import signal, optimize

C = 299792.458  # km/s
R = 6371.0

def gc_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(np.clip(a, 0, 1)))

def _peak(r, k):
    """parabolik alt-örnek tepe"""
    if 0 < k < len(r) - 1:
        a, b, c = r[k - 1], r[k], r[k + 1]
        d = a - 2 * b + c
        return k + (0.5 * (a - c) / d if d != 0 else 0.0)
    return float(k)

def prep(z, fs, hp=None, bp=None, env=None):
    """env=(lp_hz,): HF için zarf modu — taşıyıcı çevresini alçak geçirenle al, genliği kullan
    (iyonosferik faz/Doppler oynamalarından etkilenmez)."""
    if env:
        sos = signal.butter(6, env[0], 'lowpass', fs=fs, output='sos')
        a = np.abs(signal.sosfiltfilt(sos, z))
        sos2 = signal.butter(2, 2.0, 'highpass', fs=fs, output='sos')
        a = signal.sosfiltfilt(sos2, a - a.mean())
        return a / (np.std(a) + 1e-12)
    z = z - np.mean(z)
    if bp is not None:  # (f_lo, f_hi) Hz, kompleks taban bandında |f| aralığı
        sos = signal.butter(6, [bp[0], bp[1]], 'bandpass', fs=fs, output='sos')
        z = signal.sosfiltfilt(sos, z)
    elif hp:
        sos = signal.butter(6, hp, 'highpass', fs=fs, output='sos')
        z = signal.sosfiltfilt(sos, z)
    return z

def pair_lag(a, b, max_lag_s=0.03, win_s=None):
    """a,b: kiwiwav.load çıktıları (+ 'zp'). b, a'nın GPS zaman eksenine enterpolasyonla aktarılır
    (farklı örnekleme hızları desteklenir). Dönüş: (t_varış_a - t_varış_b) [s], tepe kalitesi, pencere sonuçları"""
    fs = a['fs']
    t0 = max(a['t'][0], b['t'][0]) + 0.05; t1 = min(a['t'][-1], b['t'][-1]) - 0.05
    ia = (a['t'] >= t0) & (a['t'] <= t1)
    ta, za = a['t'][ia], a['zp'][ia]
    zb = np.interp(ta, b['t'], b['zp'].real) + (1j * np.interp(ta, b['t'], b['zp'].imag) if np.iscomplexobj(b['zp']) else 0)
    n = len(za); L = int(max_lag_s * fs)
    def one(sa, sb):
        r = signal.correlate(sa, sb, mode='full', method='fft')
        mid = len(sb) - 1
        r = np.abs(r[mid - L: mid + L + 1])
        k = int(np.argmax(r))
        return (_peak(r, k) - L) / fs, r[k] / (np.median(r) + 1e-12)
    full, q = one(za, zb)
    wins = []
    if win_s:
        w = int(win_s * fs)
        for s0 in range(0, n - w + 1, w):
            wins.append(one(za[s0:s0+w], zb[s0:s0+w])[0])
    return full, q, np.array(wins)

def predicted(lat, lon, st, i, j, v=C):
    return (gc_km(lat, lon, st[i][0], st[i][1]) - gc_km(lat, lon, st[j][0], st[j][1])) / v

def grid_search(st, meas, lat_rng, lon_rng, step=0.05, v=C):
    """meas: [(i,j,dt,sigma)] -> chi2 ızgarası"""
    la = np.arange(lat_rng[0], lat_rng[1] + 1e-9, step)
    lo = np.arange(lon_rng[0], lon_rng[1] + 1e-9, step)
    LA, LO = np.meshgrid(la, lo, indexing='ij')
    chi2 = np.zeros_like(LA)
    for i, j, dt, s in meas:
        chi2 += ((predicted(LA, LO, st, i, j, v) - dt) / s) ** 2
    k = np.unravel_index(np.argmin(chi2), chi2.shape)
    return LA, LO, chi2, (LA[k], LO[k])

def refine(st, meas, x0, v=C):
    f = lambda x: [(predicted(x[0], x[1], st, i, j, v) - dt) / s for i, j, dt, s in meas]
    r = optimize.least_squares(f, x0)
    return r.x, r

# ---- Gök dalgası (skywave) modeli: küresel ayna, sanal yükseklik h (Breit-Tuve grup yolu) ----
def hop_path_km(D, h, min_elev_deg=3.0, max_hops=8):
    """Yer mesafesi D [km] için en az sekmeli geçerli yolun grup uzunluğu.
    n sekme: her sekme açısı th=D/(nR); yol = 2n*sqrt(R^2+(R+h)^2-2R(R+h)cos(th/2))."""
    D = np.asarray(D, float)
    best = np.full(D.shape, np.nan)
    for n in range(max_hops, 0, -1):  # en az sekmeli geçerli olan son yazılır
        th = D / (n * R)
        seg = np.sqrt(R**2 + (R + h)**2 - 2 * R * (R + h) * np.cos(th / 2))
        # yükselim açısı
        el = np.degrees(np.arctan2(np.cos(th / 2) - R / (R + h), np.sin(th / 2)))
        ok = el >= min_elev_deg
        best = np.where(ok, 2 * n * seg, best)
    # hiçbiri geçmezse (çok uzun) en çok sekmeli yolu kullan
    th = D / (max_hops * R)
    fallback = 2 * max_hops * np.sqrt(R**2 + (R + h)**2 - 2 * R * (R + h) * np.cos(th / 2))
    return np.where(np.isnan(best), fallback, best)

def predicted_sky(lat, lon, st, i, j, h, v=C):
    di = gc_km(lat, lon, st[i][0], st[i][1]); dj = gc_km(lat, lon, st[j][0], st[j][1])
    return (hop_path_km(di, h) - hop_path_km(dj, h)) / v
