"""Gerileme testleri.  python3 -I tests/test_regression.py [--full]
Temiz klonda çalışan sentetik uçtan uca testler + varsa gerçek kayıtlarla kontroller.
--full: gerçek kayıt gerektiren kontroller eksik kayıt yüzünden atlanırsa BAŞARISIZ sayılır."""
import sys, os, glob, json, shutil, tempfile, itertools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
import numpy as np
from grgn import kiwiwav, tdoa, pipeline, hfloc, ionoprof
import synthetic

FULL = '--full' in sys.argv
R = dict(gecti=[], atlandi=[], basarisiz=[])
def check(name, cond, info=''):
    R['gecti' if cond else 'basarisiz'].append(name); print(('✓ ' if cond else '✗ ') + name + (f'  ({info})' if info else ''))
def skip(name, why):
    if FULL: R['basarisiz'].append(name); print(f'✗ {name}  (gerekli kayıt yok: {why})')
    else: R['atlandi'].append(name); print(f'– {name}  (atlandı: {why})')

# 1) Geometri ve fizik
check('gc_km Moskova–Varşova ≈ 1150 km', abs(tdoa.gc_km(55.75, 37.62, 52.23, 21.01) - 1150) < 15)
check('ayna yolu ≥ yer mesafesi', all(hfloc.path_km(d, 250, 1) > d for d in (300, 1000, 2000)))
p = ionoprof.Profile(foF2=8.6, hmF2=247); h, hr = p.virtual_height(5.0)
check('sanal yükseklik > gerçek yansıma yüksekliği', h > hr > 100, f"h'={h:.0f} hr={hr:.0f}")

tmp = tempfile.mkdtemp(prefix='grgn_test_')
try:
    # 2) WAV: tek uzunluklu RIFF parçası (dolgu baytı) okunabilmeli
    d0 = os.path.join(tmp, 'junk'); synthetic.make_run(d0, secs=3, junk_odd=True)
    try:
        x = kiwiwav.load(sorted(glob.glob(d0 + '/*_iq.wav'))[0])
        check('WAV: tek uzunluklu JUNK parçasından sonra hizalı okuma', abs(x['fs'] - 12000) < 1 and len(x['z']) > 30000, f"fs={x['fs']:.2f}")
    except Exception as e:
        check('WAV: tek uzunluklu JUNK parçasından sonra hizalı okuma', False, str(e))

    # 3) Sentetik uçtan uca: bilinen verici, 6 alıcı, çok-yollu darbe çözücüsü (gerçek koordinat çözücüye verilmez)
    d1 = os.path.join(tmp, 'live_synthrwm9996_20260101T000000Z'); sts, TX = synthetic.make_run(d1, secs=12)
    st, data, info = pipeline.load_dir(d1)
    S = []
    for (la, lo, nm), dd in zip(st, data):
        pk, snr = hfloc.mode_peaks(dd, period=0.1, rel=0.18, search=(0, 0.03))
        if pk and snr > 12: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
    box = pipeline.search_box([s[0] for s in st], [s[1] for s in st], wide=True)
    b = hfloc.solve(S, box, period=0.1, true=TX, h_prior=(250, 40))
    check('sentetik uçtan uca: 6 alıcı, hata < 15 km', len(S) >= 5 and b['err_km'] < 15, f"{len(S)} alıcı, hata {b['err_km']:.1f} km, h={b['h']:.0f}")
    check('sentetik: serbestlik derecesi raporlanıyor (≥1)', b.get('dof', 0) >= 1 and not b.get('underdetermined'), f"dof={b.get('dof')}")

    # 4) Gerçek koordinat sızıntısı yok: aynı kayıt, truth.json varken ve yokken aynı tahmin
    o1 = pipeline.solve(d1, sky=True, env=(800,), qmin=0)
    json.dump(dict(name='sentetik', khz=9996, lat=TX[0], lon=TX[1]), open(os.path.join(d1, 'truth.json'), 'w'))
    o2 = pipeline.solve(d1, sky=True, env=(800,), qmin=0)
    s1 = next((s for s in o1.get('solutions', []) if s.get('grgn')), None); s2 = next((s for s in o2.get('solutions', []) if s.get('grgn')), None)
    same = s1 and s2 and abs(s1['lat'] - s2['lat']) < 1e-6 and abs(s1['lon'] - s2['lon']) < 1e-6
    check('gerçek koordinat çözüme sızmıyor (truth.json var/yok aynı tahmin)', bool(same),
          f"{s1 and (round(s1['lat'],3), round(s1['lon'],3))} vs {s2 and (round(s2['lat'],3), round(s2['lon'],3))}")

    # 5) Yetersiz ölçüm: 2 alıcı → konum yayımlanmamalı
    d2 = os.path.join(tmp, 'live_two'); os.makedirs(d2)
    for f in sorted(glob.glob(d1 + '/*'))[:4]:
        if f.endswith(('_iq.wav', '.txt')) and ('A_Helsinki' in f or 'B_Warszawa' in f): shutil.copy(f, d2)
    o = pipeline.solve(d2, sky=True, env=(800,), qmin=0)
    check('2 alıcı: konum yayımlanmaz (yetersiz bağımsız ölçüm)', 'error' in o and not o.get('solutions'), o.get('error', 'çözüm yayımlandı!'))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# 6) Kalibrasyon yalnız kabul edilmiş çiftleri kullanır (Astra'nın 3 alıcılı örneği)
ref = dict(stations=[dict(name=n, ok=True) for n in 'ABC'],
           pairs=[dict(a='A', b='B', dt_us=10, true_us=10, used=True), dict(a='B', b='C', dt_us=-5, true_us=-5, used=True),
                  dict(a='A', b='C', dt_us=905, true_us=5, used=False)])
bb = pipeline.station_bias(ref)
check('kalibrasyon reddedilen çifti kullanmaz', all(abs(v) < 1e-6 for v in bb.values()), str({k: round(v, 1) for k, v in bb.items()}))
ref2 = dict(stations=[dict(name=n, ok=True) for n in 'ABCD'],
            pairs=[dict(a='A', b='B', dt_us=0, true_us=0, used=True), dict(a='C', b='D', dt_us=0, true_us=0, used=False)])
check('kalibrasyon bağlantısız alıcıya gecikme yayımlamaz', set(pipeline.station_bias(ref2)) == {'A', 'B'}, str(pipeline.station_bias(ref2)))

# 7) Gerçek kayıtlar (varsa)
V = os.path.join(ROOT, 'vendor', 'TDoA')
if glob.glob(f'{V}/iq/20200813T065220Z_77500_*_iq.wav'):
    st, data = [], []
    for f in sorted(glob.glob(f'{V}/iq/20200813T065220Z_77500_*_iq.wav')):
        nm = os.path.basename(f).split('_')[2]; _, la, lo = kiwiwav.read_pos(f'{V}/gnss_pos/{nm}.txt')
        d = kiwiwav.load(f); d['zp'] = tdoa.prep(d['z'], d['fs'], bp=(20, 1000)); st.append((la, lo, nm)); data.append(d)
    meas = []
    for i, j in itertools.combinations(range(len(st)), 2):
        dt, q, w = tdoa.pair_lag(data[i], data[j], max_lag_s=0.006, win_s=2); meas.append((i, j, dt, max(np.std(w) / np.sqrt(len(w)), 3e-6)))
    LA, LO, c2, best = tdoa.grid_search(st, meas, (44, 56), (-3, 15), 0.05); x, _ = tdoa.refine(st, meas, best)
    e = tdoa.gc_km(*x, 50.0152, 9.0112); check('DCF77 arşiv (hcab14) < 5 km', e < 5, f'{e:.1f} km')
else: skip('DCF77 arşiv (hcab14) < 5 km', 'vendor/TDoA yok (bin/grgn setup)')
D = os.path.join(ROOT, 'data', 'live_rwm9996_20261128T125100Z')
if os.path.isdir(D):
    st, data, info = pipeline.load_dir(D); S = []
    for (la, lo, nm), d in zip(st, data):
        pk, snr = hfloc.mode_peaks(d, period=0.1, rel=0.18)
        if snr > 12 and pk: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
    b = hfloc.solve(S, pipeline.search_box([s[0] for s in st], [s[1] for s in st], wide=True), period=0.1, true=(56.7333, 37.6633))
    check('RWM 9996 gerçek kayıt < 25 km (kör arama alanı)', b['err_km'] < 25, f"{b['err_km']:.1f} km")
else: skip('RWM 9996 gerçek kayıt < 25 km', 'data/live_rwm9996_* yok')

print(f"\nSONUÇ: {len(R['gecti'])} geçti · {len(R['atlandi'])} atlandı · {len(R['basarisiz'])} başarısız"
      + ('' if not R['basarisiz'] else f"  → {R['basarisiz']}"))
sys.exit(1 if R['basarisiz'] else 0)
