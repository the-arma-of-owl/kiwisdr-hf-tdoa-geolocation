"""HF gök dalgası için çok-modlu varış zamanı konumlama (GRGN kendi çözücüsü).

Model: alıcı i'de k. yol (m sekme) için varış t = T0 + P(d_i, h, m)/c
  P: küresel ayna modeli grup yolu (Breit–Tuve), h: etkin sanal yükseklik (veriden kestirilir)
  T0: yayın anı + alıcı zincirinin ortak sabit gecikmesi (bilinmeyen, TDoA ile eşdeğer)
Her alıcıda katlanmış darbe profilinin türevinden birden çok yol (mod) varış anı çıkarılır;
çözücü her aday konumda ölçülen modları 1/2/3 sekmeli yollarla en iyi eşleştirir.
"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import numpy as np
from scipy import signal, optimize
from . import pulse, tdoa

R, C = 6371.0, tdoa.C
GPS_SIGMA = True   # alıcının GPS çözüm sıklığına göre zaman belirsizliği

def path_km(D, h, n):
    th = D / (n * R)
    return 2 * n * np.sqrt(R**2 + (R + h)**2 - 2 * R * (R + h) * np.cos(th / 2))

def elev_deg(D, h, n):
    th = D / (n * R)
    return np.degrees(np.arctan2(np.cos(th / 2) - R / (R + h), np.sin(th / 2)))

EDGE_BIN_US = 10.0      # katlama kutusu
EDGE_SIGMA_US = 150.0   # kenar türevi için Gauss eşleşik filtre (zaman sabitli). Sentetik testte std 50→19 µs.

def _mode_peaks_coarse(d, period, rel, win, search, tone):
    nb = int(round(period / 50e-6)); dt = period / nb
    prof, _, _ = pulse.fold_profile(d, period, nb, tone=tone)
    t50, snr, q = pulse.leading_edge(prof, period, 0.5, search=search)
    if t50 is None: return [], snr
    k = np.convolve(np.r_[q[-8:], q, q[:8]], np.hanning(9) / np.hanning(9).sum(), 'same')[8:-8]
    dq = np.gradient(k); i50 = int(t50 / dt)
    lo, hi = i50 + int(win[0] / dt), i50 + int(win[1] / dt)
    if search is not None: lo = max(lo, int(search[0] / dt) - 2)
    idx = np.arange(lo, hi) % nb; seg = dq[idx]
    pk, _ = signal.find_peaks(seg, height=rel * seg.max(), distance=int(0.25e-3 / dt))
    out = []
    for p in pk:
        a, b, c = seg[max(p - 1, 0)], seg[p], seg[min(p + 1, len(seg) - 1)]
        den = a - 2 * b + c; off = 0.5 * (a - c) / den if den != 0 else 0
        out.append(dict(t=float(((idx[p] + off) % nb) * dt), w=float(seg[p] / seg.max())))
    out.sort(key=lambda x: x['t'])
    return out, float(snr)

def mode_peaks(d, period=0.1, nb=None, rel=0.18, win=(-2.5e-3, 2.5e-3), search=None):
    """Katlanmış zarfın türevindeki tepeler = ayrı yolların varış anları (periyot içi, s).
    İnce kutular (10 µs) + zaman sabitli Gauss türev filtresi; kenar araması ayrı (100 µs) yumuşatılmış profilde."""
    from scipy.ndimage import gaussian_filter1d
    nb = nb or int(round(period / (EDGE_BIN_US * 1e-6)))
    dt = period / nb
    best = None
    for tone in (None, 1000.0, 1200.0):        # taşıyıcı anahtarlama | WWV (1000 Hz) | WWVH (1200 Hz) tikleri
        prof_, _, _ = pulse.fold_profile(d, period, nb, tone=tone)
        sm_ = gaussian_filter1d(prof_, 100e-6 / dt, mode='wrap')
        t_, snr_, q_ = pulse.leading_edge(sm_, period, 0.5, smooth=1, search=search)
        if t_ is not None and (best is None or snr_ > 1.5 * best[2]): best = (prof_, t_, snr_, q_, tone)
        if tone is None and best is not None and best[2] >= 15: break   # zarf darbesi net → ton moduna gerek yok
    if best is None: return [], 0.0
    prof, t50, snr, q, tone = best
    if tone is not None:
        # Ton darbeleri (WWV tiki) için eski kaba ölçek daha iyi çıktı (kıyas: 63 km vs 139 km) → 50 µs kutu + 450 µs pencere
        return _mode_peaks_coarse(d, period, rel, win, search, tone)
    lo_, hi_ = np.percentile(prof, 10), np.percentile(prof, 97)
    qq = (prof - lo_) / (hi_ - lo_ + 1e-12)
    dq = np.gradient(gaussian_filter1d(qq, EDGE_SIGMA_US * 1e-6 / dt, mode='wrap'))
    i50 = int(t50 / dt)
    lo, hi = i50 + int(win[0] / dt), i50 + int(win[1] / dt)
    if search is not None: lo = max(lo, int(search[0] / dt) - 2)
    idx = np.arange(lo, hi) % nb
    seg = dq[idx]
    pk, _ = signal.find_peaks(seg, height=rel * seg.max(), distance=max(int(0.25e-3 / dt), 1))
    out = []
    for p in pk:
        a, b, c = seg[max(p - 1, 0)], seg[p], seg[min(p + 1, len(seg) - 1)]
        den = a - 2 * b + c; off = 0.5 * (a - c) / den if den != 0 else 0
        out.append(dict(t=float(((idx[p] + off) % nb) * dt), w=float(seg[p] / seg.max())))
    out.sort(key=lambda x: x['t'])
    return out, float(snr)

def peaks_from_profile(prof, grid, rel=0.18, win=(-2.5e-3, 2.5e-3)):
    """Döngüsel olmayan profil (olay-eşzamanlı) için yol varış anları; t = grid ekseninde."""
    lo_, hi_ = np.percentile(prof, 10), np.percentile(prof, 97)
    q = (prof - lo_) / (hi_ - lo_ + 1e-12)
    noise = np.std(q[: len(q) // 6]) + 1e-12; snr = 1.0 / noise
    ups = np.where((q[:-1] < 0.5) & (q[1:] >= 0.5))[0]
    if not len(ups): return [], float(snr)
    i50 = ups[0]; dt = grid[1] - grid[0]
    k = np.convolve(q, np.hanning(9) / np.hanning(9).sum(), 'same')
    dq = np.gradient(k)
    a, b = max(i50 + int(win[0] / dt), 1), min(i50 + int(win[1] / dt), len(q) - 1)
    seg = dq[a:b]
    pk, _ = signal.find_peaks(seg, height=rel * seg.max(), distance=max(int(0.25e-3 / dt), 1))
    out = []
    for p in pk:
        x0, x1, x2 = seg[max(p - 1, 0)], seg[p], seg[min(p + 1, len(seg) - 1)]
        den = x0 - 2 * x1 + x2; off = 0.5 * (x0 - x2) / den if den != 0 else 0
        out.append(dict(t=float(grid[a + p] + off * dt), w=float(seg[p] / seg.max())))
    return out, float(snr)

def _unwrap(t, ref, period):
    return ref + ((t - ref + period / 2) % period - period / 2)

def solve(stations, box, period=0.1, hs=np.arange(180, 361, 10), step=0.25, sigma=40e-6, modes=(1, 2, 3),
          mode_pen=0.6, true=None, refine=True, h_prior=None):
    """h_prior=(h0, σh): iyonosfer modelinden etkin yükseklik ön bilgisi (bilinmeyen sayısını azaltır)."""
    if h_prior is not None:
        hs = np.arange(max(120, h_prior[0] - 2 * h_prior[1]), h_prior[0] + 2 * h_prior[1] + 1, 10)
    """stations: [dict(name, lat, lon, peaks=[{t,w}])]. Dönüş: en iyi (lat, lon, h, T0) + atamalar."""
    S = [s for s in stations if s['peaks']]
    if GPS_SIGMA:
        from . import kiwimeta
        for s in S:
            if s.get('host') and not s.get('_gps_sig'):
                s['sig_extra_us'] = float(np.hypot(s.get('sig_extra_us', 0.0), kiwimeta.timing_sigma_us(s['host']))); s['_gps_sig'] = True
    la = np.arange(box[0], box[1] + 1e-9, step); lo = np.arange(box[2], box[3] + 1e-9, step)
    LA, LO = np.meshgrid(la, lo, indexing='ij'); G = LA.size
    D = np.stack([tdoa.gc_km(LA.ravel(), LO.ravel(), s['lat'], s['lon']) for s in S], 1)      # [G,S]
    Pk = max(len(s['peaks']) for s in S)
    tobs = np.full((len(S), Pk), np.nan); wobs = np.zeros((len(S), Pk))
    ref = S[0]['peaks'][0]['t']
    for i, s in enumerate(S):
        for j, p in enumerate(s['peaks']):
            tobs[i, j] = _unwrap(p['t'], ref, period); wobs[i, j] = p['w']
    best = None
    cap = 9.0  # kesik karesel (robust): bir alıcı en fazla 9 σ² ceza
    for h in hs:
        P = np.stack([path_km(D, h, m) / C for m in modes], -1)                               # [G,S,M]
        E = np.stack([elev_deg(D, h, m) for m in modes], -1)
        pen = np.where(E < 2.0, 50.0, 0.0) + mode_pen * (np.arange(len(modes))[None, None, :])
        # T0 adayları: her alıcının ilk tepesi, 1 ve 2 sekme
        cands = []
        for i in range(len(S)):
            for m in range(min(2, len(modes))):
                cands.append(tobs[i, 0] - P[:, i, m])
        cost_best = np.full(G, np.inf); T0_best = np.zeros(G)
        sig_s = np.sqrt(sigma**2 + (np.array([s.get('sig_extra_us', 0.0) for s in S]) * 1e-6)**2)   # alıcı başına σ
        for T0 in cands:
            r = (tobs[None, :, :, None] - T0[:, None, None, None] - P[:, :, None, :]) / sig_s[None, :, None, None]    # [G,S,Pk,M]
            c = np.where(np.isnan(r), np.inf, r**2 + pen[:, :, None, :] + 0.5 * (1 - wobs)[None, :, :, None])
            c = np.minimum(c.reshape(G, len(S), -1).min(-1), cap).sum(-1)
            upd = c < cost_best; cost_best[upd] = c[upd]; T0_best[upd] = T0[upd]
        if h_prior is not None: cost_best = cost_best + ((h - h_prior[0]) / h_prior[1])**2
        k = int(np.argmin(cost_best))
        if best is None or cost_best[k] < best['cost']:
            best = dict(cost=float(cost_best[k]), lat=float(LA.ravel()[k]), lon=float(LO.ravel()[k]), h=float(h),
                        T0=float(T0_best[k]), surface=(LA, LO, cost_best.reshape(LA.shape)))
    if refine:
        # mlat-ng fikri: çok başlangıçlı ince çözüm + ayna/rakip çözüm kontrolü
        from scipy.ndimage import minimum_filter
        LA_, LO_, CS_ = best['surface']
        loc = np.argwhere((CS_ == minimum_filter(CS_, size=5)) & np.isfinite(CS_))
        loc = sorted(loc, key=lambda ij: CS_[tuple(ij)])
        starts = []
        for ij in loc:
            la_, lo_ = float(LA_[tuple(ij)]), float(LO_[tuple(ij)])
            if all(tdoa.gc_km(la_, lo_, a_, b_) > 100 for a_, b_ in starts): starts.append((la_, lo_))
            if len(starts) >= 4: break
        sols = []
        for la_, lo_ in starts or [(best['lat'], best['lon'])]:
            cand_ = dict(best); cand_.update(lat=la_, lon=lo_)
            # T0'ı bu noktada yeniden kestir
            cand_ = _refine(S, tobs, wobs, cand_, sigma, modes, mode_pen)
            sols.append(cand_)
        for x in sols:
            x['pcost'] = point_cost(S, tobs, wobs, x['lat'], x['lon'], x['h'], sigma, modes, mode_pen, h_prior=h_prior)
        sols.sort(key=lambda x: x['pcost'])
        best = sols[0]
        if len(sols) > 1:
            d_ = float(tdoa.gc_km(best['lat'], best['lon'], sols[1]['lat'], sols[1]['lon']))
            dc = sols[1]['pcost'] - best['pcost']
            best['rival'] = dict(lat=sols[1]['lat'], lon=sols[1]['lon'], dist_km=d_, dcost=dc)
            best['ambiguous'] = bool(d_ > 100 and dc < 2.0)   # Δχ² < 2: iki konum istatistiksel olarak ayırt edilemiyor
    best['assign'] = _assign(S, tobs, best, modes, sigma, mode_pen)
    # Belirlenebilirlik: 4 bilinmeyen (enlem, boylam, h, T0). h ön bilgisi 1 sözde-gözlem ekler.
    n_eff = best.get('n_obs', len(S)) + (1 if h_prior is not None else 0)
    best['dof'] = n_eff - 4
    if best.get('rank', 4) < 4 and h_prior is None:
        best['underdetermined'] = True; best['ambiguous'] = True
        best['note'] = f"Jacobian rankı {best['rank']} < 4: konum ve iyonosfer yüksekliği birlikte belirlenemiyor"
    elif best['dof'] < 1:
        best['no_redundancy'] = True
        best['note'] = f"fazlalık yok ({n_eff} gözlem, 4 bilinmeyen): sonuç kendi içinde denetlenemez"
    if true is not None:
        best['err_km'] = float(tdoa.gc_km(best['lat'], best['lon'], *true))
    return best

def point_cost(S, tobs, wobs, lat, lon, h, sigma=40e-6, modes=(1, 2, 3), mode_pen=0.6, cap=9.0, h_prior=None):
    D = np.array([tdoa.gc_km(lat, lon, s['lat'], s['lon']) for s in S])
    P = np.stack([path_km(D, h, m) / C for m in modes], -1)
    E = np.stack([elev_deg(D, h, m) for m in modes], -1)
    pen = np.where(E < 2.0, 50.0, 0.0) + mode_pen * np.arange(len(modes))[None, :]
    sig_s = np.sqrt(sigma**2 + (np.array([s.get('sig_extra_us', 0.0) for s in S]) * 1e-6)**2)
    best = np.inf
    for i in range(len(S)):
        for m in range(min(2, len(modes))):
            T0 = tobs[i, 0] - P[i, m]
            r = (tobs[:, :, None] - T0 - P[:, None, :]) / sig_s[:, None, None]
            c = np.where(np.isnan(r), np.inf, r**2 + pen[:, None, :] + 0.5 * (1 - wobs)[:, :, None])
            best = min(best, float(np.minimum(c.reshape(len(S), -1).min(-1), cap).sum()))
    if h_prior is not None: best += ((h - h_prior[0]) / h_prior[1])**2
    return best

def _assign(S, tobs, b, modes, sigma, mode_pen):
    out = []
    for i, s in enumerate(S):
        d = tdoa.gc_km(b['lat'], b['lon'], s['lat'], s['lon'])
        bestc = None
        for j in range(tobs.shape[1]):
            if np.isnan(tobs[i, j]): continue
            for mi, m in enumerate(modes):
                if elev_deg(d, b['h'], m) < 2: continue
                r = (tobs[i, j] - b['T0'] - path_km(d, b['h'], m) / C)
                c = (r / sigma)**2 + mode_pen * mi
                if bestc is None or c < bestc[0]: bestc = (c, j, m, r)
        if bestc: out.append(dict(name=s['name'], peak=bestc[1], hops=bestc[2], resid_us=bestc[3] * 1e6, dist_km=d))
    return out

def _refine(S, tobs, wobs, b, sigma, modes, mode_pen, iters=4):
    x = np.array([b['lat'], b['lon'], b['h'], b['T0']])
    for _ in range(iters):
        bb = dict(lat=x[0], lon=x[1], h=x[2], T0=x[3])
        asg = _assign(S, tobs, bb, modes, sigma, mode_pen)
        use = [(i, a) for i, a in enumerate(asg) if abs(a['resid_us']) < 4 * sigma * 1e6]
        if len(use) < 4: break
        def f(v):
            return [(tobs[i, a['peak']] - v[3] - path_km(tdoa.gc_km(v[0], v[1], S[i]['lat'], S[i]['lon']), v[2], a['hops']) / C) / sigma
                    for i, a in use]
        r = optimize.least_squares(f, x, x_scale=[0.5, 0.5, 20, 1e-4], bounds=([-89, -180, 100, -1], [89, 180, 500, 1]),
                                   loss='soft_l1', f_scale=2)
        x = r.x
        last = r
    if 'last' in dir(): b['rcost'] = float(2 * last.cost / max(len(last.fun), 1))   # alıcı başına normalize ki-kare
    r = last if 'last' in dir() else None
    b.update(lat=float(x[0]), lon=float(x[1]), h=float(x[2]), T0=float(x[3]))
    if r is not None:
        J = r.jac; b['n_obs'] = int(J.shape[0])
        b['rank'] = int(np.linalg.matrix_rank(J, tol=1e-6 * (np.abs(J).max() + 1e-30)))
        b['dof'] = int(J.shape[0]) - 4          # bilinmeyenler: enlem, boylam, h, T0
    # belirsizlik: Jacobian'dan kovaryans (σ ölçülen artıklarla ölçeklenir)
    try:
        J = r.jac; res = r.fun
        dof = max(len(res) - 4, 1); s2 = max(float(np.sum(res**2) / dof), 1.0)
        cov = np.linalg.pinv(J.T @ J) * s2
        cl = cov[:2, :2]
        kx = 111.32 * np.cos(np.radians(x[0])); ky = 110.57
        M = np.array([[cl[0, 0] * ky * ky, cl[0, 1] * ky * kx], [cl[0, 1] * ky * kx, cl[1, 1] * kx * kx]])  # km² (kuzey, doğu)
        w, v = np.linalg.eigh(M)
        k95 = np.sqrt(5.991)
        b['ellipse'] = dict(a_km=float(k95 * np.sqrt(max(w[1], 0))), b_km=float(k95 * np.sqrt(max(w[0], 0))),
                            az_deg=float(np.degrees(np.arctan2(v[1, 1], v[0, 1])) % 180))
        b['h_sigma'] = float(np.sqrt(cov[2, 2]))
    except Exception:
        pass
    return b

# ---- Diferansiyel kalibrasyon (DGPS benzeri): konumu bilinen referans vericiyle alıcı düzeltmeleri ----
def first_peak(st):
    return st['peaks'][0]['t'] if st['peaks'] else None

def calibrate_ref(ref_stations, ref_xy, hs=np.arange(150, 351, 5), modes=(1, 2, 3)):
    """Referans kayıtta gerçek konumda: h ve alıcı başına (sekme, düzeltme c_i) — ilk tepe kullanılır.
    c_i = t_i - K - P(d_i,h,m_i)/c ; K tüm alıcılarda ortak (medyan) sabit."""
    best = None
    for h in hs:
        rows = []
        for s in ref_stations:
            t = first_peak(s)
            if t is None: continue
            d = tdoa.gc_km(*ref_xy, s['lat'], s['lon'])
            rows.append((s, t, d))
        if len(rows) < 3: return None
        t = np.array([r[1] for r in rows])
        # her alıcı için sekme: medyan K ile en yakın
        K = np.median(t - np.array([path_km(r[2], h, 1) / C for r in rows]))
        for _ in range(3):
            hop = [min((m for m in modes if elev_deg(r[2], h, m) >= 2), key=lambda m: abs(r[1] - K - path_km(r[2], h, m) / C)) for r in rows]
            p = np.array([path_km(r[2], h, m) / C for r, m in zip(rows, hop)])
            K = np.median(t - p)
        res = t - K - p
        cost = np.sqrt(np.mean(np.minimum(res**2, (300e-6)**2)))
        if best is None or cost < best['rms']:
            best = dict(h=float(h), K=float(K), rms=float(cost),
                        corr={r[0]['name']: dict(c=float(e), hops=int(m)) for r, e, m in zip(rows, res, hop)})
    return best

def solve_diff(tgt_stations, cal, box, step=0.1, sigma=30e-6, mode_pen=1.5, true=None):
    """Hedef ilk tepeleri − referans düzeltmesi; T0 bilinmez (TDoA). Sekme seçimi referanstakiyle aynı tercih edilir."""
    S = [s for s in tgt_stations if s['name'] in cal['corr'] and s['peaks']]
    if len(S) < 3: return None
    h = cal['h']
    t = np.array([first_peak(s) - cal['corr'][s['name']]['c'] for s in S])
    t = t[0] + ((t - t[0] + 0.05) % 0.1 - 0.05) if np.ptp(t) > 0.05 else t
    la = np.arange(box[0], box[1] + 1e-9, step); lo = np.arange(box[2], box[3] + 1e-9, step)
    LA, LO = np.meshgrid(la, lo, indexing='ij')
    D = np.stack([tdoa.gc_km(LA.ravel(), LO.ravel(), s['lat'], s['lon']) for s in S], 1)
    Pm = np.stack([path_km(D, h, m) / C for m in (1, 2, 3)], -1)                      # [G,S,3]
    E = np.stack([elev_deg(D, h, m) for m in (1, 2, 3)], -1)
    pref = np.array([cal['corr'][s['name']]['hops'] for s in S])
    pen = np.where(E < 2, 1e3, 0) + mode_pen * (np.arange(1, 4)[None, None, :] != pref[None, :, None])
    best_cost = np.full(LA.size, np.inf); bestT0 = np.zeros(LA.size)
    for i in range(len(S)):
        for m in range(3):
            T0 = t[i] - Pm[:, i, m]
            r = (t[None, :, None] - T0[:, None, None] - Pm) / sigma
            c = np.minimum((r**2 + pen).min(-1), 25).sum(-1)
            u = c < best_cost; best_cost[u] = c[u]; bestT0[u] = T0[u]
    k = int(np.argmin(best_cost))
    x0 = [LA.ravel()[k], LO.ravel()[k], bestT0[k]]
    hop = [int(np.argmin(((t[i] - x0[2] - Pm[k, i]) / sigma)**2 + pen[k, i])) + 1 for i in range(len(S))]
    f = lambda v: [(t[i] - v[2] - path_km(tdoa.gc_km(v[0], v[1], S[i]['lat'], S[i]['lon']), h, hop[i]) / C) / sigma for i in range(len(S))]
    r = optimize.least_squares(f, x0, x_scale=[0.5, 0.5, 1e-4], loss='soft_l1', f_scale=2)
    out = dict(lat=float(r.x[0]), lon=float(r.x[1]), n=len(S), hops=dict(zip([s['name'] for s in S], hop)),
               resid_us=[float(v * sigma * 1e6) for v in r.fun], surface=(LA, LO, best_cost.reshape(LA.shape)))
    # belirsizlik: maliyet yüzeyinde min+6 (≈%95, 2 serbestlik) içindeki alan
    cs = best_cost.reshape(LA.shape); m = cs <= cs.min() + 6
    out['region'] = dict(lat=(float(LA[m].min()), float(LA[m].max())), lon=(float(LO[m].min()), float(LO[m].max())))
    if true is not None: out['err_km'] = float(tdoa.gc_km(out['lat'], out['lon'], *true))
    return out

# ---- Dürüst belirsizlik: jackknife + rakip minimumlar + ampirik ölçek ----
CAL_PATH = (_R + '/data/uncertainty_scale.json')

def uncertainty(stations, box, period=0.1, base=None, step=0.5):
    """base: solve() çıktısı. Dönüş: dict(r95_km, jack=[(lat,lon)], rivals=[(lat,lon,Δcost)], scale)"""
    import json, os
    S = [s for s in stations if s['peaks']]
    if base is None: base = solve(S, box, period=period, step=step)
    jack = []
    if len(S) >= 5:
        for k in range(len(S)):
            b = solve(S[:k] + S[k + 1:], box, period=period, step=step)
            jack.append((b['lat'], b['lon']))
    d = [float(tdoa.gc_km(base['lat'], base['lon'], la, lo)) for la, lo in jack]
    n = len(d)
    # sağlam jackknife: birini-dışarıda-bırak çözümlerinin uzaklıklarının %80'liği; çok oynatanlar = kritik alıcı
    jk = float(np.quantile(d, 0.8)) if n else 0.0
    med = float(np.median(d)) if n else 0.0
    critical = [S[k]['name'] for k, dk in enumerate(d) if dk > max(4 * med, 50)]
    ell = (base.get('ellipse') or {}).get('a_km', 0.0)
    # rakip minimumlar: maliyet yüzeyinde ana çözümden >150 km uzakta, maliyeti min+6 içinde olan yerel minimumlar
    rivals = []
    LA, LO, CS = base['surface']
    mn = CS.min()
    from scipy.ndimage import minimum_filter
    loc = (CS == minimum_filter(CS, size=5)) & (CS <= mn + 6)
    for la, lo, c in zip(LA[loc], LO[loc], CS[loc]):
        if tdoa.gc_km(base['lat'], base['lon'], la, lo) > 150: rivals.append((float(la), float(lo), float(c - mn)))
    scale = 1.0
    if os.path.exists(CAL_PATH):
        scale = float(json.load(open(CAL_PATH)).get('scale', 1.0))
    r95 = max(jk, ell, 5.0) * scale
    return dict(r95_km=r95, jack_km=jk, ellipse_km=ell, rivals=rivals[:5], scale=scale, jack=jack, critical=critical)

def calibrate_scale(validation_path=(_R + '/data/validation.jsonl'), target=0.95):
    """Doğrulama kütüğünden: hata/r95 oranlarının %95'liği → ölçek (en az 1)."""
    import json
    q = []
    for l in open(validation_path):
        r = json.loads(l)
        for m in r['methods'].values():
            if m.get('r95_raw_km'): q.append(m['err_km'] / m['r95_raw_km'])
    if len(q) < 8: return None
    s = max(1.0, float(np.quantile(q, target)))
    json.dump(dict(scale=s, n=len(q), coverage_raw=float(np.mean(np.array(q) <= 1))), open(CAL_PATH, 'w'))
    return s


def heatmap(b, max_cells=90):
    """Çözüm maliyet yüzeyinden olasılık ısı haritası: p ∝ exp(-(χ²-χ²min)/2), 0..255 tamsayı ızgara."""
    LA, LO, CS = b['surface']
    p = np.exp(-(CS - np.nanmin(CS)) / 2); p[~np.isfinite(p)] = 0
    sy = max(1, int(np.ceil(LA.shape[0] / max_cells))); sx = max(1, int(np.ceil(LA.shape[1] / max_cells)))
    p = p[::sy, ::sx]; la = LA[::sy, 0]; lo = LO[0, ::sx]
    return dict(s=float(la.min()), n=float(la.max()), w=float(lo.min()), e=float(lo.max()),
                v=np.round(255 * p / (p.max() + 1e-12)).astype(int).tolist())
