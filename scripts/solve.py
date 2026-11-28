"""Kullanım: solve.py KAYIT_DIZINI [--true LAT,LON] [--hp HZ] [--bp LO,HI] [--win S] [--qmin Q] [--box S,N,W,E]"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, glob, os, itertools, argparse, json
sys.path.insert(0, (_R + '/grgn'))
import numpy as np
import kiwiwav, tdoa
ap = argparse.ArgumentParser()
ap.add_argument('dir'); ap.add_argument('--true'); ap.add_argument('--hp', type=float, default=0)
ap.add_argument('--bp'); ap.add_argument('--win', type=float, default=2.0)
ap.add_argument('--qmin', type=float, default=0); ap.add_argument('--box')
ap.add_argument('--maxlag', type=float, default=0.03); ap.add_argument('--png')
ap.add_argument('--sky', action='store_true', help='gök dalgası modeli, h tahmin edilir')
a = ap.parse_args()
TRUE = tuple(map(float, a.true.split(','))) if a.true else None
bp = tuple(map(float, a.bp.split(','))) if a.bp else None
st, data = [], []
for f in sorted(glob.glob(os.path.join(a.dir, '*_iq.wav'))):
    name = os.path.basename(f).split('_', 2)[2].rsplit('_iq', 1)[0]
    pos = [p for p in glob.glob(os.path.join(a.dir, '*.txt')) + glob.glob(os.path.join(a.dir, 'gnss_pos', '*.txt'))
           if os.path.basename(p)[:-4] in (name, name.split('_', 1)[-1])]
    if not pos: print('konum yok:', name); continue
    _, la, lo = kiwiwav.read_pos(pos[0])
    try:
        d = kiwiwav.load(f)
    except Exception as e:
        print(f'{name}: atlandı ({e})'); continue
    if d['last_gpsfix'] > 10:
        print(f'{name}: GPS zamanı eski (last={d["last_gpsfix"]}), atlandı'); continue
    d['zp'] = tdoa.prep(d['z'], d['fs'], hp=a.hp or None, bp=bp)
    st.append((la, lo, name)); data.append(d)
    p = 20*np.log10(np.std(d['z'])+1e-12)
    print(f"{name:14s} {la:8.4f} {lo:9.4f} fs={d['fs']:.3f} süre={d['t'][-1]-d['t'][0]:.1f}s taze={d['n_fresh']} seviye={p:.0f} dBFS")
meas, rows = [], []
for i, j in itertools.combinations(range(len(st)), 2):
    dt, q, w = tdoa.pair_lag(data[i], data[j], max_lag_s=a.maxlag, win_s=a.win)
    s = max(np.std(w) / np.sqrt(len(w)), 3e-6) if len(w) > 2 else 30e-6
    line = f"{st[i][2]:>14s}-{st[j][2]:<14s} {dt*1e6:9.1f} µs q={q:5.1f} σ={s*1e6:6.1f}µs"
    if TRUE:
        tr = tdoa.predicted(*TRUE, st, i, j); line += f"  gerçek {tr*1e6:9.1f}  fark {(dt-tr)*1e6:7.1f} µs"
    ok = q >= a.qmin
    print(line + ('' if ok else '  [düşük kalite, atıldı]'))
    if ok: meas.append((i, j, dt, s))
if len(meas) < 2: sys.exit('yetersiz ölçüm')
lats = [s[0] for s in st]; lons = [s[1] for s in st]
box = list(map(float, a.box.split(','))) if a.box else [min(lats)-5, max(lats)+5, min(lons)-8, max(lons)+8]
LA, LO, chi2, best = tdoa.grid_search(st, meas, box[:2], box[2:], 0.02)
x, r = tdoa.refine(st, meas, best)
# sağlam (robust) çözüm: soft_l1
from scipy import optimize
f = lambda x: [(tdoa.predicted(x[0], x[1], st, i, j) - dt)/s for i, j, dt, s in meas]
xr = optimize.least_squares(f, x, loss='soft_l1', f_scale=3).x
res = {'n_stations': len(st), 'n_pairs': len(meas), 'ls': list(map(float, x)), 'robust': list(map(float, xr))}
print(f"çözüm (LS):     {x[0]:.4f} {x[1]:.4f}")
print(f"çözüm (robust): {xr[0]:.4f} {xr[1]:.4f}")
if TRUE:
    e1, e2 = tdoa.gc_km(*x, *TRUE), tdoa.gc_km(*xr, *TRUE)
    print(f"hata: LS {e1:.1f} km, robust {e2:.1f} km"); res.update(err_ls_km=float(e1), err_robust_km=float(e2))
if a.png:
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.contourf(LO, LA, np.log10(chi2 - chi2.min() + 1), 30, cmap='magma_r')
    for la, lo, n in st: ax.plot(lo, la, 'c^'); ax.text(lo, la, ' '+n, fontsize=7, color='k')
    ax.plot(xr[1], xr[0], 'b+', ms=14, label='tahmin')
    if TRUE: ax.plot(TRUE[1], TRUE[0], 'g*', ms=14, label='gerçek')
    ax.legend(); ax.set_xlabel('boylam'); ax.set_ylabel('enlem'); ax.set_title(os.path.basename(a.dir.rstrip('/')))
    fig.savefig(a.png, dpi=120, bbox_inches='tight')
if a.sky:
    def skygrid(h, step=0.1):
        la = np.arange(box[0], box[1]+1e-9, step); lo = np.arange(box[2], box[3]+1e-9, step)
        LA2, LO2 = np.meshgrid(la, lo, indexing='ij'); c2 = np.zeros_like(LA2)
        for i, j, dt, s_ in meas: c2 += ((tdoa.predicted_sky(LA2, LO2, st, i, j, h) - dt)/s_)**2
        k = np.unravel_index(np.argmin(c2), c2.shape); return c2[k], (LA2[k], LO2[k])
    cands = [(skygrid(h), h) for h in range(150, 451, 50)]
    (c2, (la0, lo0)), h0 = min(cands, key=lambda t: t[0][0])
    g = lambda x: [(tdoa.predicted_sky(x[0], x[1], st, i, j, x[2]) - dt)/s_ for i, j, dt, s_ in meas]
    xs = optimize.least_squares(g, [la0, lo0, h0], bounds=([-90, -180, 90], [90, 180, 600]), loss='soft_l1', f_scale=3).x
    print(f"çözüm (gök dalgası): {xs[0]:.4f} {xs[1]:.4f}  h={xs[2]:.0f} km")
    res['sky'] = list(map(float, xs))
    if TRUE:
        e3 = tdoa.gc_km(xs[0], xs[1], *TRUE); print(f"hata (gök dalgası): {e3:.1f} km"); res['err_sky_km'] = float(e3)
json.dump(res, open(os.path.join(a.dir, 'result.json'), 'w'), indent=1)
