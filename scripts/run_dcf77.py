import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, glob, os, itertools
sys.path.insert(0, (_R + '/grgn'))
import numpy as np
import kiwiwav, tdoa
V = (_R + '/vendor/TDoA')
DCF = (50.0152, 9.0112)
stamp = sys.argv[1] if len(sys.argv) > 1 else '20200813T065220Z'
hp = float(sys.argv[2]) if len(sys.argv) > 2 else 0
files = sorted(glob.glob(f'{V}/iq/{stamp}_77500_*_iq.wav'))
st, data = [], []
for f in files:
    name = os.path.basename(f).split('_')[2]
    _, la, lo = kiwiwav.read_pos(f'{V}/gnss_pos/{name}.txt')
    d = kiwiwav.load(f)
    d['zp'] = tdoa.prep(d['z'], d['fs'], hp=hp or None)
    st.append((la, lo, name)); data.append(d)
    print(f"{name:8s} {la:8.4f} {lo:8.4f} fs={d['fs']:.3f} n={len(d['z'])} süre={d['t'][-1]-d['t'][0]:.1f}s fresh={d['n_fresh']} last={d['last_gpsfix']}")
meas = []
for i, j in itertools.combinations(range(len(st)), 2):
    dt, q, w = tdoa.pair_lag(data[i], data[j], win_s=2)
    true = tdoa.predicted(*DCF, st, i, j)
    s = max(np.std(w) / np.sqrt(len(w)), 2e-6) if len(w) > 2 else 20e-6
    meas.append((i, j, dt, s))
    print(f"{st[i][2]}-{st[j][2]}: ölçülen {dt*1e6:9.1f} µs  gerçek {true*1e6:9.1f} µs  fark {(dt-true)*1e6:7.1f} µs (~{(dt-true)*tdoa.C:.1f} km)  q={q:.1f}  pencere std={np.std(w)*1e6:.1f} µs")
LA, LO, chi2, best = tdoa.grid_search(st, meas, (44, 56), (-3, 15), 0.02)
x, r = tdoa.refine(st, meas, best)
err = tdoa.gc_km(x[0], x[1], *DCF)
print(f"çözüm: {x[0]:.4f} {x[1]:.4f}  DCF77'ye uzaklık: {err:.1f} km")
