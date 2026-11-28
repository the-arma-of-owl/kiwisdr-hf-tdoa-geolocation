"""Gerçek konumda fizik modellerini karşılaştır: her alıcının ölçülen tepeleri vs model yolları, ortak K ile."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, json, datetime, numpy as np
sys.path.insert(0, (_R + ''))
from grgn import ionoprof, tdoa, hfloc, pipeline
T = (56.7333, 37.6633); C = tdoa.C
raw = json.load(open((_R + '/data_iono/stations.json')))
now = datetime.datetime(2026, 11, 28, 13, 0)
near = [x for x in raw if x['station'] and x['time'] and 45 < float(x['station']['latitude']) < 62 and (float(x['station']['longitude']) % 360) < 45
        and abs((now - datetime.datetime.fromisoformat(x['time'])).total_seconds()) < 3 * 3600]
def med(k):
    v = [float(x[k]) for x in near if x.get(k) not in (None, '')]; return float(np.median(v)) if v else None
P = {k: med(k) for k in ('foe', 'hme', 'fof2', 'hmf2', 'scalef2')}
print('bölgesel iyonosfer', P)
runs = [('data/live_rwm9996_20261128T125100Z', 9.996), ('data/live_rwm4996_20261128T132100Z', 4.996)]
obs = []
for D, fk in runs:
    st, data, info = pipeline.load_dir((_R + '/') + D)
    for (la, lo, nm), d in zip(st, data):
        pk, snr = hfloc.mode_peaks(d, rel=0.15)
        if snr < 12 or not pk: continue
        obs.append(dict(f=fk, name=nm, dist=tdoa.gc_km(*T, la, lo), peaks=[p['t'] for p in pk], w=[p['w'] for p in pk]))

def evaluate(pred_fn, label):
    # her gözlem için ilk tepe ↔ en yakın model yolu; K ortak (medyan), 2 tur
    K = 1.2e-3
    for _ in range(3):
        res = []
        for o in obs:
            cands = pred_fn(o['f'], o['dist'])
            t = o['peaks'][0]
            if not cands: continue
            k, v = min(cands.items(), key=lambda kv: abs(t - K - kv[1]))
            res.append((o, k, t - K - v))
        K += np.median([r[2] for r in res])
    r = np.array([x[2] for x in res]) * 1e6
    print(f"\\n{label}: K={K*1e3:.3f} ms  RMS={np.sqrt(np.mean(r**2)):.1f} µs  medyan|r|={np.median(abs(r)):.1f} µs")
    for o, k, e in res: print(f"   {o['f']:.3f} {o['name']:13s} {o['dist']:5.0f} km  {k:6s} {e*1e6:7.1f} µs")
    return K

for hfix in (230, 250):
    evaluate(lambda f, d, h=hfix: {f"{n}F": hfloc.path_km(d, h, n) / C for n in (1, 2, 3) if hfloc.elev_deg(d, h, n) >= 2}, f'ayna h={hfix}')
prof = ionoprof.Profile(foE=P['foe'] or 3.0, hmE=P['hme'] or 108, foF2=P['fof2'], hmF2=P['hmf2'], HF=P['scalef2'] or 40)
tabs = {f: ionoprof.ray_table(prof, f) for _, f in runs}
def ray_pred(f, d):
    mp = ionoprof.mode_paths(tabs[f], [d])
    return {k[2]: v[0] / C for k, v in mp.items() if not np.isnan(v[0])}
evaluate(ray_pred, 'ışın izleme (canlı profil)')
