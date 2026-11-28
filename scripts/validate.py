"""Doğrulama ölçümü: bilinen vericiyi kaydet (ya da var olan kaydı al), tüm yöntemlerle çöz, kütüğe yaz.
python3 -I scripts/validate.py --name gloria6140 --khz 6140 --lat 49.72 --lon 6.25 [--tx "Radio Gloria, Junglinster"] [--dir mevcut_kayit] [--n 12] [--secs 60]"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, os, json, argparse, datetime, glob
sys.path.insert(0, (_R + ''))
import numpy as np
from grgn import select, record, pipeline, hfloc, audiotdoa, tdoa, bias, iono, stability

ap = argparse.ArgumentParser()
ap.add_argument('--name', required=True); ap.add_argument('--khz', type=float, required=True)
ap.add_argument('--lat', type=float, required=True); ap.add_argument('--lon', type=float, required=True)
ap.add_argument('--tx', default=''); ap.add_argument('--dir'); ap.add_argument('--n', type=int, default=6)
ap.add_argument('--unknown', action='store_true'); ap.add_argument('--secs', type=int, default=60); ap.add_argument('--dmin', type=float, default=150); ap.add_argument('--dmax', type=float, default=2500)
a = ap.parse_args()
TRUE = None if a.unknown else (a.lat, a.lon)
# Kör doğrulama: çözücü ve alıcı seçimi gerçek koordinatı görmez; sahadaki gibi yalnız kaba bir bölge bilinir.
if a.unknown:
    REGION = (a.lat, a.lon)
else:
    import random, math as _m
    _r = random.Random(f'{a.name}{a.khz}'); _d = _r.uniform(150, 400) / 111.0; _b = _r.uniform(0, 2 * _m.pi)
    REGION = (a.lat + _d * _m.cos(_b), a.lon + _d * _m.sin(_b) / max(_m.cos(_m.radians(a.lat)), 0.2))

import fcntl
_lock = open((_R + '/data/.measure.lock'), 'w')
if not a.dir:
    fcntl.flock(_lock, fcntl.LOCK_EX)          # aynı anda tek kayıt (alıcılara çift bağlantı açılmasın)
if a.dir:
    D = a.dir
else:
    ch = select.pick_gdop(REGION[0], REGION[1], n=a.n, khz=a.khz, dmin=max(a.dmin, 400), dmax=max(a.dmax, 2600))
    seen = set(); sts = []
    for c in ch:
        s = c['station']
        while s in seen: s += 'x'
        seen.add(s); sts.append((c['host'], c['port'], s))
    D, status = record.record(sts, a.khz, a.name, tlimit=a.secs)
    print(D); [print(' ', k, v) for k, v in status.items()]
if not a.unknown: json.dump(dict(name=a.tx or a.name, khz=a.khz, lat=a.lat, lon=a.lon), open(os.path.join(D, 'truth.json'), 'w'))
else: json.dump(dict(name=a.tx or a.name, khz=a.khz, guess=[a.lat, a.lon]), open(os.path.join(D, 'target.json'), 'w'))

fcntl.flock(_lock, fcntl.LOCK_UN)
st, data, info = pipeline.load_dir(D)
lats = [s[0] for s in st] + [REGION[0]]; lons = [s[1] for s in st] + [REGION[1]]   # gerçek koordinat DEĞİL, kaba bölge
box = pipeline.search_box(lats, lons, wide=True)
res = dict(time=os.path.basename(D), tx=a.tx or a.name, khz=a.khz, true=TRUE, n_rx=len(st), methods={})

per = pipeline.pulse_period(data)
_nm = (a.tx or '').lower()
if per is None and any(k in _nm for k in ('wwv', 'chu', 'bpm', 'yva', 'lol', 'hla')): per = 1.0   # saniye tiki (ton darbesi zarfta zayıf)
if per:
    S = []
    for (la, lo, nm), d in zip(st, data):
        TS = any(k in (a.tx or '').lower() for k in ('wwv', 'chu', 'rwm', 'bpm', 'yva', 'lol', 'hla'))
        pk, snr = hfloc.mode_peaks(d, period=per, rel=0.18, search=(0.0, min(0.03, per * 0.3)) if TS else None)
        if snr > 12 and pk: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
    if len(S) >= 4:
        hp = iono.h_prior_for(D, [(c['lat'], c['lon']) for c in S])
        b = hfloc.solve(S, box, period=per, true=TRUE, h_prior=hp)
        U = hfloc.uncertainty(S, box, period=per, base=b)
        res['methods']['darbe çok-yollu'] = dict(lat=b['lat'], lon=b['lon'], h=b['h'], err_km=b.get('err_km'), n=len(S), ellipse=b.get('ellipse'),
                                               r95_raw_km=U['r95_km'] / U['scale'], r95_km=U['r95_km'], rivals=U['rivals'], critical=U['critical'],
                                               ambiguous=b.get('ambiguous'), rival=b.get('rival'))

cand, r = audiotdoa.candidates_joint(st, data)[:2]
host_of = {}
rj_ = os.path.join(D, 'record.json')
if os.path.exists(rj_):
    for h_, p_, s_ in json.load(open(rj_))['stations']: host_of[s_] = f'{h_}:{p_}'
for c in cand: c['host'] = host_of.get(c['name'])
good = [c for c in cand if c.get('ref') or (c['snr'] > 6 and c.get('q', 0) > 6)]
print('ses SNR/q:', [(c['name'], round(c['snr'], 1), round(c.get('q', 0), 1), [round(p['t'] * 1e3, 3) for p in c['peaks']]) for c in cand])
if len(good) >= 4:
    hp = iono.h_prior_for(D, [(c['lat'], c['lon']) for c in good])
    try: res['stability'] = stability.apply(good, stability.audio_jitter(st, data, r))
    except Exception: pass
    b = hfloc.solve(good, box, period=1.0, true=TRUE, h_prior=hp)
    U = hfloc.uncertainty(good, box, period=1.0, base=b)
    res['methods']['ses GCC-PHAT çok-yollu'] = dict(lat=b['lat'], lon=b['lon'], h=b['h'], err_km=b.get('err_km'), n=len(good), ellipse=b.get('ellipse'),
                                                    r95_raw_km=U['r95_km'] / U['scale'], r95_km=U['r95_km'], rivals=U['rivals'], critical=U['critical'],
                                                    ambiguous=b.get('ambiguous'), rival=b.get('rival'),
                                                    assign=[{k: (float(v) if isinstance(v, np.floating) else v) for k, v in x.items()} for x in b['assign']])
    # düz (yer dalgası) model: ilk tepe
    from scipy import optimize
    G = [c for c in good if c['peaks']]
    t = np.array([c['peaks'][0]['t'] for c in G])
    f = lambda v: [(v[2] + tdoa.gc_km(v[0], v[1], c['lat'], c['lon']) / tdoa.C - tt) / 30e-6 for c, tt in zip(G, t)]
    best = min((optimize.least_squares(f, [la0, lo0, 0], loss='soft_l1', f_scale=2) for la0 in np.linspace(box[0], box[1], 6) for lo0 in np.linspace(box[2], box[3], 6)), key=lambda z: z.cost)
    res['methods']['ses düz model'] = dict(lat=float(best.x[0]), lon=float(best.x[1]), err_km=float(tdoa.gc_km(best.x[0], best.x[1], *TRUE)) if TRUE else None, n=len(G))

# gerçek konumda artıklar → alıcı gecikme kütüğü
good_ = [c for c in cand if c.get('ref') or (c['snr'] > 6 and c.get('q', 0) > 6)]
src_ = good_
if per and 'S' in dir() and len(S) >= 4:
    for c in S: c['host'] = host_of.get(c['name'])
    src_ = S
rt = bias.residuals_at_truth(src_, TRUE) if TRUE else None
if rt:
    res['truth_fit'] = dict(h=rt['h'], rms_us=rt['rms_us'])
    bias.record_run(os.path.basename(D), a.khz, rt)
# alıcı gecikmesi düzeltmeli çözüm (bu ölçüm hariç tutularak öğrenilmiş gecikmeler — sızıntı yok)
B = bias.estimate_kalman(exclude_run=os.path.basename(D))
if B and len(good_) >= 4:
    import copy
    gc_ = bias.apply(copy.deepcopy(good_), B, ref_host=[c for c in good_ if c.get('ref')][0].get('host'))
    nb = sum(1 for c in gc_ if 'bias_us' in c)
    if nb >= 2:
        b = hfloc.solve(gc_, box, period=1.0, true=TRUE, h_prior=hp)
        res['methods']['ses + alıcı gecikme düzeltmesi'] = dict(lat=b['lat'], lon=b['lon'], h=b['h'], err_km=b.get('err_km'), n=len(gc_), n_bias=nb)
for k, v in res['methods'].items():
    if v.get('err_km') is None: print(f"{k:28s} konum {v['lat']:.3f},{v['lon']:.3f}  ({v['n']} alıcı)" + (f"  %95 yarıçap {v['r95_km']:.0f} km" if v.get('r95_km') else '')); continue
    print(f"{k:28s} hata {v['err_km']:7.1f} km  ({v['n']} alıcı)" + (f"  %95 yarıçap {v['r95_km']:.0f} km {'İÇİNDE' if v['err_km'] <= v['r95_km'] else 'DIŞINDA'}" if v.get('r95_km') else ''))
with open((_R + '/data/') + ('locate.jsonl' if a.unknown else 'validation.jsonl'), 'a') as fp: fp.write(json.dumps(res) + '\n')
# alıcı kalite sicili
q = {}
rj = os.path.join(D, 'record.json')
if os.path.exists(rj):
    R = json.load(open(rj))
    for (h, p, s) in R['stations']:
        ok = R['status'][s]['ok'] and any(i['name'] == s and i['ok'] for i in info)
        q[f'{h}:{p}'] = 'good' if ok else 'bad'
    select.update_quality(q)
