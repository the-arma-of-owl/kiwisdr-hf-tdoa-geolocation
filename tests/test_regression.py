"""Gerileme testleri: bilinen kayıtlar bilinen hata sınırlarının altında kalmalı.
Çalıştır: python3 -I tests/test_regression.py"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, os, glob, itertools
sys.path.insert(0, (_R + ''))
import numpy as np
from grgn import kiwiwav, tdoa, pipeline, hfloc, ionoprof

FAIL = []
def check(name, cond, info=''):
    print(('✓ ' if cond else '✗ ') + name + (f'  ({info})' if info else '')); cond or FAIL.append(name)

# 1) Geometri: büyük daire ve ayna yolu
check('gc_km Moskova–Varşova ≈ 1150 km', abs(tdoa.gc_km(55.75, 37.62, 52.23, 21.01) - 1150) < 15)
check('ayna yolu ≥ yer mesafesi', all(hfloc.path_km(d, 250, 1) > d for d in (300, 1000, 2000)))
p = ionoprof.Profile(foF2=8.6, hmF2=247)
h, hr = p.virtual_height(5.0)
check('sanal yükseklik > gerçek yansıma yüksekliği', h > hr > 100, f'h\'={h:.0f} hr={hr:.0f}')

# 2) hcab14 arşivi DCF77 (2020) — düz model < 5 km
V = (_R + '/vendor/TDoA')
if os.path.isdir(V):
    st, data = [], []
    for f in sorted(glob.glob(f'{V}/iq/20200813T065220Z_77500_*_iq.wav')):
        nm = os.path.basename(f).split('_')[2]
        _, la, lo = kiwiwav.read_pos(f'{V}/gnss_pos/{nm}.txt')
        d = kiwiwav.load(f); d['zp'] = tdoa.prep(d['z'], d['fs'], bp=(20, 1000)); st.append((la, lo, nm)); data.append(d)
    meas = []
    for i, j in itertools.combinations(range(len(st)), 2):
        dt, q, w = tdoa.pair_lag(data[i], data[j], max_lag_s=0.006, win_s=2)
        meas.append((i, j, dt, max(np.std(w) / np.sqrt(len(w)), 3e-6)))
    LA, LO, c2, best = tdoa.grid_search(st, meas, (44, 56), (-3, 15), 0.05)
    x, _ = tdoa.refine(st, meas, best)
    e = tdoa.gc_km(*x, 50.0152, 9.0112)
    check('DCF77 arşiv 2020 < 5 km', e < 5, f'{e:.1f} km')

# 3) Canlı DCF77 ve RWM 9996 (varsa)
D = (_R + '/data/live_dcf77_20261128T122418Z')
if os.path.isdir(D):
    o = pipeline.solve(D, maxlag=0.006)
    e = o['solutions'][0]['err_km']; check('DCF77 canlı < 10 km', e < 10, f'{e:.1f} km')
D = (_R + '/data/live_rwm9996_20261128T125100Z')
if os.path.isdir(D):
    st, data, info = pipeline.load_dir(D)
    S = []
    for (la, lo, nm), d in zip(st, data):
        pk, snr = hfloc.mode_peaks(d, period=0.1, rel=0.18)
        if snr > 12 and pk: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
    b = hfloc.solve(S, [42, 68, 10, 62], period=0.1, true=(56.7333, 37.6633))
    check('RWM 9996 çok-yollu < 15 km', b['err_km'] < 15, f"{b['err_km']:.1f} km, h={b['h']:.0f}")

print('\nSONUÇ:', 'HEPSİ GEÇTİ' if not FAIL else f'{len(FAIL)} BAŞARISIZ: {FAIL}')
sys.exit(1 if FAIL else 0)
