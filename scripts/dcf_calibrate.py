"""DCF77 (77.5 kHz, Mainflingen) yer dalgasıyla alıcı gecikmesi kalibrasyonu.
İyonosfer yok → ölçülen artık ≈ alıcının kendi gecikmesi. Her turda 2 sabit çapa + 4 dönen alıcı (≤6 kuralı).
python3 -I scripts/dcf_calibrate.py --rounds 8 --every 10 --dmax 500"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, os, json, time, argparse, itertools, datetime, fcntl
sys.path.insert(0, (_R + ''))
import numpy as np
from grgn import select, record, pipeline, tdoa, bias, kiwimeta
DCF = (50.0152, 9.0112)
ap = argparse.ArgumentParser(); ap.add_argument('--rounds', type=int, default=8); ap.add_argument('--every', type=int, default=10)
ap.add_argument('--dmin', type=float, default=80); ap.add_argument('--dmax', type=float, default=500); a = ap.parse_args()
LOG = (_R + '/data/campaign.log')
def log(m):
    l = f"{datetime.datetime.utcnow():%H:%M:%S} [DCF77] {m}"; print(l, flush=True); open(LOG, 'a').write(l + '\n')

C = [c for c in select.candidates(*DCF, a.dmin, a.dmax, 77.5) if c['free'] >= 1]
M = kiwimeta.load()
C = [c for c in C if M.get(f"{c['host']}:{c['port']}", {}).get('fixes_min', 0) >= 20]     # GPS'i sağlam olanlar
# çapalar: farklı yönlerde, en sağlam iki alıcı
C.sort(key=lambda c: (-c['free'], c['dist']))
anchors = []
for c in C:
    if not anchors or abs(((c['brg'] - anchors[0]['brg'] + 180) % 360) - 180) > 120: anchors.append(c)
    if len(anchors) == 2: break
rest = [c for c in C if c not in anchors]
log(f"{len(C)} uygun alıcı; çapalar: {[x['name'][:25] for x in anchors]}")
for rnd in range(a.rounds):
    grp = rest[rnd * 4:(rnd + 1) * 4]
    if len(grp) < 2: break
    sts, seen = [], set()
    for c in anchors + grp:
        s = f"S{int(c['brg']//45)}_{''.join(ch for ch in c['name'] if ch.isalnum())[:12]}"
        while s in seen: s += 'x'
        seen.add(s); sts.append((c['host'], c['port'], s))
    lock = open((_R + '/data/.measure.lock'), 'w'); fcntl.flock(lock, fcntl.LOCK_EX)
    D, status = record.record(sts, 77.5, 'dcf77cal', tlimit=30)
    fcntl.flock(lock, fcntl.LOCK_UN)
    json.dump(dict(name='DCF77 Mainflingen', khz=77.5, lat=DCF[0], lon=DCF[1]), open(os.path.join(D, 'truth.json'), 'w'))
    st, data, info = pipeline.load_dir(D, bp=(20, 1000))
    host = {s_: f'{h_}:{p_}' for h_, p_, s_ in sts}
    if len(st) < 3: log(f"tur {rnd}: yetersiz alıcı ({len(st)})"); continue
    # referans: çapa varsa çapa; her alıcının referansa göre gecikmesi
    r = next((i for i, x in enumerate(st) if host.get(x[2]) in [f"{c['host']}:{c['port']}" for c in anchors]), 0)
    rows = []
    for i, x in enumerate(st):
        if i == r: rows.append((x, 0.0, 99)); continue
        dt, q, w = tdoa.pair_lag(data[i], data[r], max_lag_s=0.006, win_s=2)
        rows.append((x, dt, q))
    good = [(x, dt, q) for x, dt, q in rows if q > 5]
    res = []
    for x, dt, q in good:
        pred = (tdoa.gc_km(*DCF, x[0], x[1]) - tdoa.gc_km(*DCF, st[r][0], st[r][1])) / tdoa.C
        res.append(dict(name=x[2], host=host.get(x[2]), dist=round(float(tdoa.gc_km(*DCF, x[0], x[1]))), hops=0,
                        resid_us=float((dt - pred) * 1e6), r_us=10.0))
    if len(res) >= 3:
        bias.record_run(os.path.basename(D), 77.5, dict(h=0, rows=res))
        log(f"tur {rnd}: {len(res)} alıcı artık (µs): {[(z['name'][:14], round(z['resid_us'])) for z in res]}")
    else:
        log(f"tur {rnd}: az korelasyon ({len(res)})")
    if rnd < a.rounds - 1: time.sleep(a.every * 60)
log('DCF77 kalibrasyonu bitti')
