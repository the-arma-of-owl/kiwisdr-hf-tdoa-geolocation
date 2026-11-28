"""Kayıt dizinini çözüp arayüz için JSON üretir."""
import glob, os, itertools, json
import numpy as np
from scipy import optimize
from . import kiwiwav, tdoa

KNOWN = {'dcf77': ('DCF77 Mainflingen', 50.0152, 9.0112), 'rwm': ('RWM Taldom', 56.7333, 37.6633)}

def independent_pairs(meas, n_st):
    """Çift ölçümlerinin (t_i − t_j) bağımsız sayısı = insidans matrisinin rankı (bağlı alıcı sayısı − 1)."""
    if not meas: return 0
    A = np.zeros((len(meas), n_st))
    for k, (i, j, *_ ) in enumerate(meas): A[k, i] = 1; A[k, j] = -1
    return int(np.linalg.matrix_rank(A))

def search_box(lats, lons, wide=False):
    """Arama kutusu: alıcıların (ve kaba bölgenin) çevresi. HF'de verici alıcı ağının dışında olabilir → geniş pay."""
    ml, mo = (12, 22) if wide else (5, 8)
    return [max(-85, min(lats) - ml), min(85, max(lats) + ml), min(lons) - mo, max(lons) + mo]

def guess_true(dirname):
    tj = os.path.join(dirname, 'truth.json')
    if os.path.exists(tj):
        t = json.load(open(tj)); return (t['name'], t['lat'], t['lon'])
    n = os.path.basename(dirname.rstrip('/')).lower()
    for k, v in KNOWN.items():
        if k in n: return v
    return None

def load_dir(d, hp=None, bp=(20, 1000), max_last=10, env=None):
    st, data, info = [], [], []
    for f in sorted(glob.glob(os.path.join(d, '*_iq.wav'))):
        name = os.path.basename(f).split('_', 2)[2].rsplit('_iq', 1)[0]
        pos = [p for p in glob.glob(os.path.join(d, '*.txt')) + glob.glob(os.path.join(d, 'gnss_pos', '*.txt'))
               if os.path.basename(p)[:-4] == name]
        rec = {'name': name, 'ok': False}
        if not pos: rec['why'] = 'konum dosyası yok'; info.append(rec); continue
        _, la, lo = kiwiwav.read_pos(pos[0]); rec.update(lat=la, lon=lo)
        try:
            x = kiwiwav.load(f)
        except Exception as e:
            rec['why'] = str(e); info.append(rec); continue
        rec.update(fs=x['fs'], dur=float(x['t'][-1] - x['t'][0]), last_gps=x['last_gpsfix'])
        if x['last_gpsfix'] > max_last:
            rec['why'] = f'GPS zamanı eski ({x["last_gpsfix"]})'; info.append(rec); continue
        x['zp'] = tdoa.prep(x['z'], x['fs'], hp=hp, bp=bp, env=env)
        rec['ok'] = True; rec['idx'] = len(st)
        st.append((la, lo, name)); data.append(x); info.append(rec)
    return st, data, info

def hyperbola(st, i, j, dt, box, step=0.05, sky_h=None):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    la = np.arange(box[0], box[1] + 1e-9, step); lo = np.arange(box[2], box[3] + 1e-9, step)
    LA, LO = np.meshgrid(la, lo, indexing='ij')
    P = tdoa.predicted_sky(LA, LO, st, i, j, sky_h) if sky_h else tdoa.predicted(LA, LO, st, i, j)
    cs = plt.contour(LO, LA, P - dt, levels=[0]); plt.close()
    return [[[float(p[1]), float(p[0])] for p in seg[::2]] for seg in cs.allsegs[0] if len(seg) > 3]

def solve(d, bp=(20, 1000), maxlag=0.012, qmin=5.0, win=2.0, box=None, sky=False, env=None, iono_sd=None):
    st, data, info = load_dir(d, bp=bp, env=env)
    true = guess_true(d)
    pairs, meas = [], []
    for i, j in itertools.combinations(range(len(st)), 2):
        dt, q, w = tdoa.pair_lag(data[i], data[j], max_lag_s=maxlag, win_s=win)
        s = max(np.std(w) / np.sqrt(len(w)), 3e-6) if len(w) > 2 else 30e-6
        lim = tdoa.gc_km(st[i][0], st[i][1], st[j][0], st[j][1]) / tdoa.C * 1.1 + 3e-4  # fiziksel üst sınır
        phys = abs(dt) <= lim
        p = dict(a=st[i][2], b=st[j][2], dt_us=dt * 1e6, q=float(q), sigma_us=s * 1e6, used=bool(q >= qmin and phys),
                 why=None if phys else 'fiziksel sınır aşıldı (saat hatası?)')
        if q < qmin: p['why'] = 'düşük korelasyon'
        if true: p['true_us'] = float(tdoa.predicted(true[1], true[2], st, i, j) * 1e6)
        pairs.append(p)
        if p['used']: meas.append((i, j, dt, s))
    # çiftlerinin çoğu elenen alıcıyı işaretle
    for rec in info:
        if not rec.get('ok'): continue
        mine = [p for p in pairs if rec['name'] in (p['a'], p['b'])]
        if mine and sum(p['used'] for p in mine) < len(mine) / 2:
            rec['ok'] = False; rec['why'] = 'çiftlerinin çoğu tutarsız'
            for p in mine: p['used'] = False; p['why'] = p['why'] or 'alıcı elendi'
    meas = [(i, j, p['dt_us'] * 1e-6, p['sigma_us'] * 1e-6) for (i, j), p in zip(itertools.combinations(range(len(st)), 2), pairs) if p['used']]
    out = dict(dir=os.path.basename(d.rstrip('/')), stations=info, pairs=pairs,
               true=dict(name=true[0], lat=true[1], lon=true[2]) if true else None)
    n_ind = independent_pairs(meas, len(st))
    out['independent_measurements'] = n_ind
    if n_ind < 2:   # düz model: enlem+boylam (yayın anı çift farkıyla düşer) → en az 2 bağımsız fark
        out['error'] = f'yetersiz bağımsız ölçüm ({n_ind}); konum belirlenemez'; return out
    # Arama bölgesi YALNIZ alıcılardan (+ varsa kullanıcının kaba bölgesinden). Gerçek koordinat yalnız puanlamada kullanılır.
    lats = [s[0] for s in st]; lons = [s[1] for s in st]
    tg = os.path.join(d, 'target.json')
    if os.path.exists(tg):
        g = json.load(open(tg)).get('guess')
        if g: lats.append(g[0]); lons.append(g[1])
    box = box or search_box(lats, lons)
    LA, LO, chi2, best = tdoa.grid_search(st, meas, box[:2], box[2:], 0.05)
    f = lambda x: [(tdoa.predicted(x[0], x[1], st, i, j) - dt) / s for i, j, dt, s in meas]
    x = optimize.least_squares(f, best, loss='soft_l1', f_scale=3).x
    sol = [dict(model='düz (yer mesafesi)', lat=float(x[0]), lon=float(x[1]))]
    h = None
    if sky and n_ind < 3:   # gök dalgası: enlem, boylam, h → en az 3 bağımsız fark gerekir
        out.setdefault('notes', []).append(f'gök dalgası (enlem, boylam, h) çözümü atlandı: {n_ind} bağımsız ölçüm < 3 bilinmeyen')
    if sky and n_ind >= 3:
        def g(v): return [(tdoa.predicted_sky(v[0], v[1], st, i, j, v[2]) - dt) / s for i, j, dt, s in meas]
        cands = []
        for h0 in range(150, 451, 50):
            r = optimize.least_squares(g, [x[0], x[1], h0], bounds=([-90, -180, 90], [90, 180, 600]), loss='soft_l1', f_scale=3)
            cands.append((r.cost, r.x))
        xs = min(cands, key=lambda t: t[0])[1]; h = float(xs[2])
        rr = optimize.least_squares(g, xs, bounds=([-90, -180, 90], [90, 180, 600]))
        rank = int(np.linalg.matrix_rank(rr.jac, tol=1e-6 * np.abs(rr.jac).max()))
        if rank >= 3:
            sol.append(dict(model=f'gök dalgası (h={h:.0f} km)', lat=float(xs[0]), lon=float(xs[1]), h=h))
        else:
            out.setdefault('notes', []).append(f'gök dalgası çözümü atlandı: Jacobian rankı {rank} < 3 (h belirlenemiyor)')
    if sky and iono_sd:
        from . import iono as _io
        def hpath(lat, lon, k):  # alıcı k ile verici adayı arasındaki yolun orta noktasında ölçülen hmF2
            return _io.idw((lat + st[k][0]) / 2, (lon + st[k][1]) / 2, iono_sd, 'hmf2', default=250.0)
        def pred(v, i, j):
            hi, hj = hpath(v[0], v[1], i), hpath(v[0], v[1], j)
            di = tdoa.gc_km(v[0], v[1], st[i][0], st[i][1]); dj = tdoa.gc_km(v[0], v[1], st[j][0], st[j][1])
            return (tdoa.hop_path_km(di, hi) - tdoa.hop_path_km(dj, hj)) / tdoa.C
        gi = lambda v: [(pred(v, i, j) - dt) / s for i, j, dt, s in meas]
        xi = optimize.least_squares(gi, x, loss='soft_l1', f_scale=3, diff_step=1e-4).x
        hs = [hpath(xi[0], xi[1], k) for k in range(len(st))]
        sol.append(dict(model=f'canlı iyonosonda (hmF2 {min(hs):.0f}–{max(hs):.0f} km)', lat=float(xi[0]), lon=float(xi[1]), iono=True))
        out['iono_used'] = len(iono_sd)
    # ---- GRGN çok-yollu darbe çözücüsü (darbeli zaman sinyalleri) ----
    if sky:
        try:
            from . import hfloc
            per = pulse_period(data)
            if per:
                hs_ = []
                for (la_, lo_, nm), x_ in zip(st, data):
                    pk, snr = hfloc.mode_peaks(x_, period=per)
                    if snr > 12 and pk: hs_.append(dict(name=nm, lat=la_, lon=lo_, peaks=pk))
                if len(hs_) >= 4:
                    from . import iono as _io
                    bb = search_box(lats, lons, wide=True)
                    hp = _io.h_prior_for(d, [(x['lat'], x['lon']) for x in hs_])
                    b = hfloc.solve(hs_, bb, period=per, h_prior=hp)
                    out['heat'] = hfloc.heatmap(b)
                    sol.insert(0, dict(model=f'GRGN çok-yollu (h={b["h"]:.0f} km)', lat=b['lat'], lon=b['lon'], h=b['h'],
                                       ellipse=b.get('ellipse'), rival=b.get('rival'), ambiguous=b.get('ambiguous'), note=b.get('note'), dof=b.get('dof'), assign=[{k: (float(v) if isinstance(v, (np.floating,)) else v) for k, v in a.items()} for a in b['assign']], grgn=True))
                    out['pulse_period'] = per
        except Exception as e:
            out['grgn_error'] = str(e)
    # ---- ses (GCC-PHAT) çok-yollu + öğrenilmiş alıcı gecikmeleri ----
    if sky and not out.get('pulse_period'):
        try:
            from . import audiotdoa, hfloc, bias
            raw_st, raw_data = st, data
            cand, r_ = audiotdoa.candidates_joint(raw_st, raw_data)[:2]
            rj = os.path.join(d, 'record.json'); host_of = {}
            if os.path.exists(rj):
                for h_, p_, s_ in json.load(open(rj))['stations']: host_of[s_] = f'{h_}:{p_}'
            for c in cand: c['host'] = host_of.get(c['name'])
            good = [c for c in cand if c.get('ref') or (c['snr'] > 6 and c.get('q', 0) > 6)]
            if len(good) >= 4:
                B = bias.estimate_kalman(exclude_run=os.path.basename(d.rstrip('/')))
                refh = [c for c in good if c.get('ref')][0].get('host')
                if B: bias.apply(good, B, ref_host=refh)
                from . import iono as _io, stability
                bb = search_box(lats, lons, wide=True)
                hp = _io.h_prior_for(d, [(x['lat'], x['lon']) for x in good])
                b = hfloc.solve(good, bb, period=1.0, h_prior=hp)
                U = hfloc.uncertainty(good, bb, period=1.0, base=b)
                out['heat'] = hfloc.heatmap(b)
                try: out['stability'] = stability.apply(good, stability.audio_jitter(raw_st, raw_data, r_))
                except Exception: pass
                sol.insert(0, dict(model=f'GRGN ses çok-yollu (h={b["h"]:.0f} km)', lat=b['lat'], lon=b['lon'], h=b['h'], grgn=True,
                                   r95_km=U['r95_km'], critical=U['critical'], rival=b.get('rival'), ambiguous=b.get('ambiguous'), note=b.get('note'), dof=b.get('dof'),
                                   ellipse=dict(a_km=U['r95_km'], b_km=U['r95_km'], az_deg=0),
                                   assign=[{k: (float(v) if isinstance(v, np.floating) else v) for k, v in a.items()} for a in b['assign']]))
        except Exception as e:
            out['grgn_error'] = str(e)
    if true:
        for s_ in sol: s_['err_km'] = float(tdoa.gc_km(s_['lat'], s_['lon'], true[1], true[2]))
    out['solutions'] = sol
    out['box'] = box
    for p_, (i, j, dt, s) in zip([p for p in pairs if p['used']], meas):
        p_['curve'] = hyperbola(st, i, j, dt, box, sky_h=h)
    json.dump(out, open(os.path.join(d, 'result_ui.json'), 'w'))
    return out

def pulse_period(data):
    """Zarfta 10 Hz ya da 1 Hz darbe treni var mı? Varsa periyodu döndür."""
    from scipy import signal as _sg
    best = None
    for x in data[:6]:
        z, fs = x['z'], x['fs']
        a = np.abs(z) - np.mean(np.abs(z)); n = len(a)
        F = np.abs(np.fft.rfft(a)); fr = np.fft.rfftfreq(n, 1 / fs); base = np.median(F[(fr > 0.3) & (fr < 30)]) + 1e-12
        for f0, per in ((10.0, 0.1), (1.0, 1.0)):
            k = np.argmin(abs(fr - f0)); v = F[k - 3:k + 4].max() / base
            if v > 30 and (best is None or v > best[0]): best = (v, per)
    return best[1] if best else None

# ---- Referans verici kalibrasyonu ----
def station_bias(ref_result, sky_h=None):
    """Konumu bilinen bir kayıttan alıcı başına gecikme sapması b_i [µs] (Σb=0 kısıtıyla en küçük kareler).
    ölçülen_ij - teorik_ij ≈ b_i - b_j"""
    ok = {s['name'] for s in ref_result['stations'] if s.get('ok')}
    used = [p for p in ref_result['pairs'] if p.get('used') and p['a'] in ok and p['b'] in ok and 'true_us' in p]
    # yalnız kabul edilmiş çiftlerle birbirine bağlanan en büyük bileşen (bağlantısız alıcıya ortak gecikme yayımlanmaz)
    adj = {}
    for p in used: adj.setdefault(p['a'], set()).add(p['b']); adj.setdefault(p['b'], set()).add(p['a'])
    comps, seen = [], set()
    for n0 in adj:
        if n0 in seen: continue
        stack, comp = [n0], set()
        while stack:
            n = stack.pop()
            if n in comp: continue
            comp.add(n); stack.extend(adj[n] - comp)
        seen |= comp; comps.append(comp)
    if not comps: return {}
    names = sorted(max(comps, key=len))
    idx = {n: k for k, n in enumerate(names)}
    rows, rhs = [], []
    for p in used:
        if p['a'] in idx and p['b'] in idx:
            r = np.zeros(len(names)); r[idx[p['a']]] = 1; r[idx[p['b']]] = -1
            rows.append(r); rhs.append(p['dt_us'] - p['true_us'])
    rows.append(np.ones(len(names))); rhs.append(0.0)
    b, *_ = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)
    return dict(zip(names, map(float, b)))

def solve_calibrated(d, bias, env=(800,), maxlag=0.012, box=None):
    """bias ile düzeltilmiş çiftlerle (düz model) çözüm; biası olmayan alıcılar dışarıda kalır."""
    st, data, info = load_dir(d, env=env)
    meas = []
    for i, j in itertools.combinations(range(len(st)), 2):
        a, b = st[i][2], st[j][2]
        if a not in bias or b not in bias: continue
        dt, q, w = tdoa.pair_lag(data[i], data[j], max_lag_s=maxlag, win_s=2.0)
        s = max(np.std(w) / np.sqrt(len(w)), 3e-6) if len(w) > 2 else 30e-6
        meas.append((i, j, dt - (bias[a] - bias[b]) * 1e-6, s))
    lats = [s[0] for s in st]; lons = [s[1] for s in st]
    box = box or [min(lats) - 6, max(lats) + 6, min(lons) - 6, max(lons) + 14]
    LA, LO, chi2, best = tdoa.grid_search(st, meas, box[:2], box[2:], 0.05)
    f = lambda x: [(tdoa.predicted(x[0], x[1], st, i, j) - dt) / s for i, j, dt, s in meas]
    r = optimize.least_squares(f, best, loss='soft_l1', f_scale=3)
    return dict(lat=float(r.x[0]), lon=float(r.x[1]), n_pairs=len(meas), st=st, meas=meas)
