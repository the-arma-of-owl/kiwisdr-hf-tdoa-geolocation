"""Gerçek konumda model karşılaştırması: ayna (h ön bilgisi) vs PyIRI+iyonosonda ışın izleme. (.venv ile çalıştır)"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, json, re, datetime, glob, os
sys.path.insert(0, (_R + ''))
import numpy as np
from grgn import pipeline, hfloc, audiotdoa, tdoa, ionoprof, iono, globaliono
C = tdoa.C
RUNS = [('data/live_rwm9996_20261128T125100Z', (56.7333, 37.6633), 9.996, 0.1, 'rwm'),
        ('data/live_rwm4996_20261128T132100Z', (56.7333, 37.6633), 4.996, 0.1, 'rwm'),
        ('data/live_wwvcolorad5000_20261128T142554Z', (40.6783, -105.0403), 5.0, 1.0, 'wwv'),
        ('data/live_gloria6140_20261128T142008Z', (49.72, 6.25), 6.14, None, 'ses'),
        ('data/live_gloria6140_20261128T142223Z', (49.72, 6.25), 6.14, None, 'ses')]
def first_peaks(D, per, kind):
    st, data, info = pipeline.load_dir((_R + '/') + D)
    if per:
        S = []
        for (la, lo, nm), d in zip(st, data):
            pk, snr = hfloc.mode_peaks(d, period=per, rel=0.18, search=(0, min(0.03, per * 0.3)))
            if snr > 12 and pk: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
        return S
    cand, r = audiotdoa.candidates_joint(st, data)[:2]
    return [c for c in cand if c.get('ref') or (c['snr'] > 6 and c.get('q', 0) > 6)]
def fit(S, T, pred):
    """her alıcı: aday tepeler × model yolları; ortak K ile en iyi eşleşme, 3 tur."""
    rows = [(s, pred(s)) for s in S]; rows = [(s, P) for s, P in rows if P]
    K = np.median([s['peaks'][0]['t'] - min(P.values()) for s, P in rows])
    for _ in range(4):
        res = [min(((p['t'] - K - v), k) for p in s['peaks'] for k, v in P.items()) if False else
               min((((p['t'] - K - v), k) for p in s['peaks'] for k, v in P.items()), key=lambda z: abs(z[0])) for s, P in rows]
        K += np.median([r[0] for r in res])
    r = np.array([x[0] for x in res]) * 1e6
    return float(np.sqrt(np.mean(np.minimum(r**2, 300**2)))), [(s['name'][:12], k, round(e)) for (s, P), (e0, k), e in zip(rows, res, r)]
for D, T, f, per, kind in RUNS:
    S = first_peaks(D, per, kind)
    m = re.search(r'(\d{8}T\d{6})Z', D); when = datetime.datetime.strptime(m[1], '%Y%m%dT%H%M%S')
    sd = iono.sondes_at(when) if not os.path.exists((_R + '/') + D + '/iono.json') else json.load(open((_R + '/') + D + '/iono.json'))
    hp = iono.h_prior_for((_R + '/') + D, [(s['lat'], s['lon']) for s in S])
    f_eff = globaliono.effective_f107(when, sd) or 110
    mir = lambda s: {f'{n}F': hfloc.path_km(tdoa.gc_km(*T, s['lat'], s['lon']), hp[0], n) / C for n in (1, 2, 3)
                     if hfloc.elev_deg(tdoa.gc_km(*T, s['lat'], s['lon']), hp[0], n) >= 2}
    cache = {}
    def ray(s):
        d = float(tdoa.gc_km(*T, s['lat'], s['lon'])); out = {}
        for n in (1, 2, 3):
            # sekme orta noktaları; her birinin profili
            tot = 0.0; ok = True
            for k in range(n):
                fr = (k + 0.5) / n
                la = T[0] + (s['lat'] - T[0]) * fr; lo = T[1] + (s['lon'] - T[1]) * fr
                key = (round(la, 1), round(lo, 1))
                if key not in cache:
                    prof, _ = ionoprof.iri_profile(la, lo, when, f_eff, sd)
                    cache[key] = ionoprof.ray_table(prof, f, betas=np.arange(1.0, 70, 0.25))
                br = cache[key]; best = None
                for b in br:
                    if b['D'][0] <= d / n <= b['D'][-1]:
                        P = np.interp(d / n, b['D'], b['P']); bet = np.interp(d / n, b['D'], b['beta'])
                        if bet >= 1.0 and (best is None or P < best[0]): best = (P, b['layer'])
                if best is None: ok = False; break
                tot += best[0]
            if ok: out[f'{n}hop'] = tot / C
        return out
    r1, a1 = fit(S, T, mir); r2, a2 = fit(S, T, ray)
    print(f"{D[10:40]:30s} n={len(S)}  ayna(h={hp[0]:.0f}) RMS {r1:6.1f} µs | ışın izleme RMS {r2:6.1f} µs   (F10.7eff {f_eff})")
    print('    ayna  :', a1); print('    ışın  :', a2)
