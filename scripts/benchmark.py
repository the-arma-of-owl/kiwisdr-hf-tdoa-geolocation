"""Kıyas: gerçek konumu bilinen tüm kayıtları aynı ayarlarla çöz, hata ve %95 yarıçapını listele (kütüğe yazmaz).
python3 -I scripts/benchmark.py [--tag isim]"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, os, glob, json, argparse, time
sys.path.insert(0, (_R + ''))
import numpy as np
from grgn import pipeline, hfloc, audiotdoa, tdoa, bias, iono, stability
ap = argparse.ArgumentParser(); ap.add_argument('--tag', default=''); ap.add_argument('--joint', action='store_true'); ap.add_argument('--bias', action='store_true'); ap.add_argument('--hprior', action='store_true'); ap.add_argument('--tid', action='store_true'); ap.add_argument('--nogps', action='store_true')
ap.add_argument('--fast', action='store_true', help='belirsizlik (jackknife) hesaplama'); a = ap.parse_args()
TS = ('wwv', 'chu', 'rwm', 'bpm')

def truth_of(D):
    tj = os.path.join(D, 'truth.json')
    if os.path.exists(tj): t = json.load(open(tj)); return (t['lat'], t['lon']), t['name'], t['khz']
    n = os.path.basename(D).lower()
    if 'rwm9996' in n: return (56.7333, 37.6633), 'RWM', 9996
    if 'rwm4996' in n: return (56.7333, 37.6633), 'RWM', 4996
    return None, None, None

rows = []
for D in sorted(glob.glob((_R + '/data/live_*'))):
    T, name, khz = truth_of(D)
    if not T or 'dcf77' in D: continue
    st, data, info = pipeline.load_dir(D)
    if len(st) < 4: continue
    lats = [s[0] for s in st]; lons = [s[1] for s in st]          # gerçek koordinat arama alanına girmez
    box = pipeline.search_box(lats, lons, wide=True)
    per = pipeline.pulse_period(data)
    if per is None and any(k in (name or '').lower() for k in ('wwv', 'chu', 'bpm')): per = 1.0
    t0 = time.time()
    if per:
        ts = any(k in (name or '').lower() for k in TS)
        S = []
        for (la, lo, nm), d in zip(st, data):
            pk, snr = hfloc.mode_peaks(d, period=per, rel=0.18, search=(0.0, min(0.03, per * 0.3)) if ts else None)
            if snr > 12 and pk: S.append(dict(name=nm, lat=la, lon=lo, peaks=pk))
        meth, P = 'darbe', per
    else:
        cand, r = (audiotdoa.candidates_joint(st, data)[:2] if a.joint else audiotdoa.candidates(st, data))
        S = [c for c in cand if c.get('ref') or (c['snr'] > 6 and c.get('q', 0) > 6)]
        meth, P = 'ses', 1.0
    if len(S) < 4: rows.append((os.path.basename(D), meth, len(S), None, None)); continue
    rj = os.path.join(D, 'record.json'); ho = {}
    if os.path.exists(rj):
        for h_, p_, s_ in json.load(open(rj))['stations']: ho[s_] = f'{h_}:{p_}'
    for c in S: c['host'] = ho.get(c['name'])
    if a.bias:   # birini-dışarıda-bırak: bu kayıt hariç öğrenilen gecikmeler
        B = bias.estimate_kalman(exclude_run=os.path.basename(D))
        ref = [c for c in S if c.get('ref')]
        bias.apply(S, B, ref_host=ref[0].get('host') if ref else None)
    tidinfo = None
    if a.tid:
        if per:
            jit = {nm: stability.pulse_jitter(d, per, (0.0, min(0.03, per * 0.3)) if ts else None) for (la_, lo_, nm), d in zip(st, data)}
            jit = {k: v for k, v in jit.items() if v is not None}
        else:
            jit = stability.audio_jitter(st, data, r)
        tidinfo = stability.apply(S, jit)
    hfloc.GPS_SIGMA = not a.nogps
    hp = iono.h_prior_for(D, [(c['lat'], c['lon']) for c in S]) if a.hprior else None
    b = hfloc.solve(S, box, period=P, true=T, h_prior=hp)
    r95 = None if a.fast else hfloc.uncertainty(S, box, period=P, base=b)['r95_km']
    rows.append((os.path.basename(D), meth, len(S), b['err_km'], r95))
    print(f"   {os.path.basename(D)[5:30]} h_önbilgi={hp} h={b['h']:.0f} belirsiz={b.get('ambiguous')} TID={tidinfo}")
print(f"\n== KIYAS {a.tag}")
errs = []
for n, m, k, e, r in rows:
    print(f"{n[5:40]:36s} {m:5s} {k:2d} alıcı  hata {('%7.1f km' % e) if e is not None else '   yetersiz'}" + (f"  r95 {r:5.0f} {'✓' if e <= r else '✗'}" if r else ''))
    if e is not None: errs.append(e)
print(f"medyan {np.median(errs):.1f} km | ortalama {np.mean(errs):.1f} km | n={len(errs)}")
json.dump(dict(tag=a.tag, rows=rows), open(f(_R + '/data/bench_{a.tag or "x"}.json'), 'w'))
