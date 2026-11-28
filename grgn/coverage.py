"""Küresel kapsama haritası: her ızgara hücresi için (a) 400–2600 km içindeki TDoA-hazır alıcı sayısı,
(b) en iyi 6 alıcıyla (açgözlü GDOP) beklenen 1σ yatay konum hatası (ayna modeli, h=250 km, σ=40 µs)."""
import csv, json, math, os, time
import numpy as np
from . import tdoa, hfloc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _ready():
    from . import kiwimeta
    M = kiwimeta.load(); out = []
    for x in csv.DictReader(open(os.path.join(ROOT, 'data_receivers', 'all_stations.csv'))):
        if x['tdoa_class'] != 'Kullanılabilir': continue
        try: la, lo = float(x['lat']), float(x['lon'])
        except ValueError: continue
        out.append((la, lo))
    # aynı yerdeki kopyaları seyrelt (60 km)
    keep = []
    for p in out:
        if all(tdoa.gc_km(p[0], p[1], q[0], q[1]) > 60 for q in keep[-400:]): keep.append(p)
    return np.array(keep)

def _dPdd(D, h=250.0):
    n = np.ones_like(D)
    for k in (1, 2, 3):
        bad = hfloc.elev_deg(D, h, n) < 3; n = np.where(bad, n + 1, n)
    e = 1.0
    return (hfloc.path_km(D + e, h, n) - hfloc.path_km(D - e, h, n)) / (2 * e)

def cell_error(lat, lon, R, n_pick=6, dmin=400, dmax=2600, sigma_us=40.0):
    D = tdoa.gc_km(lat, lon, R[:, 0], R[:, 1]); m = (D >= dmin) & (D <= dmax)
    cnt = int(m.sum())
    if cnt < 4: return cnt, None
    Dm = D[m]; la, lo = R[m, 0], R[m, 1]
    brg = np.radians(np.degrees(np.arctan2(np.radians(lo - lon) * np.cos(np.radians(lat)), np.radians(la - lat))) % 360)
    k = _dPdd(Dm) / tdoa.C * 1e6 / sigma_us
    J = np.stack([k * -np.cos(brg), k * -np.sin(brg), np.full_like(k, 1 / sigma_us)], 1)
    chosen = []
    # açgözlü: Fisher matrisinin konum bloğu izini küçült
    F = np.diag([1e-6, 1e-6, 1e-6])
    for _ in range(min(n_pick, cnt)):
        best, bv = None, np.inf
        for i in range(len(J)):
            if i in chosen: continue
            Fi = F + np.outer(J[i], J[i])
            try: v = np.trace(np.linalg.inv(Fi)[:2, :2]) if len(chosen) >= 2 else -np.linalg.det(Fi[:2, :2] + 1e-9)
            except np.linalg.LinAlgError: continue
            if v < bv: best, bv = i, v
        chosen.append(best); F = F + np.outer(J[best], J[best])
    cov = np.linalg.inv(F)
    return cnt, float(np.sqrt(cov[0, 0] + cov[1, 1]))

def build(step=5.0, path=None):
    R = _ready(); t = time.time()
    lats = np.arange(-80, 80.01, step); lons = np.arange(-180, 180, step)
    E = np.full((len(lats), len(lons)), np.nan); N = np.zeros_like(E)
    for i, la in enumerate(lats):
        for j, lo in enumerate(lons):
            c, e = cell_error(la + step / 2, lo + step / 2, R)
            N[i, j] = c; E[i, j] = e if e is not None else np.nan
    out = dict(step=step, lat0=float(lats[0]), lon0=float(lons[0]), n_receivers=int(len(R)), built=time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime()),
               err=np.where(np.isnan(E), -1, np.round(E, 1)).tolist(), count=N.astype(int).tolist(), secs=round(time.time() - t, 1))
    json.dump(out, open(path or os.path.join(ROOT, 'data_receivers', 'coverage.json'), 'w'))
    return out

if __name__ == '__main__':
    o = build(); e = np.array(o['err'], float); e = e[e > 0]
    print('hücre', e.size, 'süre', o['secs'], 's', 'medyan 1σ', round(float(np.median(e)), 1), 'km', '<15 km oranı', round(float((e < 15).mean()), 2))
