"""Alıcı başına sabit gecikme (donanım/yazılım zinciri) kestirimi — doğrulama ölçümlerinin gerçek konumdaki artıklarından.
Her ölçümde artıklar ortak bir sabite kadar tanımlıdır → ölçüm içi medyan çıkarılır; alıcı başına sağlam medyan."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import json, os, re, numpy as np
from . import tdoa, hfloc
PATH = (_R + '/data/residuals.jsonl')

def residuals_at_truth(cands, true, hs=range(150, 401, 10), modes=(1, 2, 3)):
    """cands: [dict(name,lat,lon,peaks,ref?,host?)] ; t referansa göre. En iyi h ve sekme atamasıyla artıklar (µs)."""
    C = tdoa.C; best = None
    for h in hs:
        rows = []
        for c in cands:
            d = float(tdoa.gc_km(*true, c['lat'], c['lon']))
            P = {m: hfloc.path_km(d, h, m) / C for m in modes if hfloc.elev_deg(d, h, m) >= 2}
            if P: rows.append((c, d, P))
        if len(rows) < 4: continue
        # T0 ortak: her (alıcı, tepe, sekme) için t - P; konsensüs = medyan
        def assign(T0):
            out = []
            for c, d, P in rows:
                v = min(((p['t'] - T0 - P[m]), m) for p in c['peaks'] for m in P for _ in [0] if True)
                v = min((((p['t'] - T0 - P[m]), m) for p in c['peaks'] for m in P), key=lambda z: abs(z[0]))
                out.append((c, d, v[1], v[0]))
            return out
        T0 = float(np.median([c['peaks'][0]['t'] - P[min(P)] for c, d, P in rows]))
        for _ in range(4):
            out = assign(T0); T0 += float(np.median([o[3] for o in out]))
        out = assign(T0); r = np.array([o[3] for o in out])
        cost = float(np.sqrt(np.mean(np.minimum(r**2, (300e-6)**2))))
        if best is None or cost < best[0]: best = (cost, h, out)
    if not best: return None
    cost, h, out = best
    return dict(h=h, rms_us=cost * 1e6, rows=[dict(name=o[0]['name'], host=o[0].get('host'), dist=round(o[1]), hops=o[2], resid_us=o[3] * 1e6) for o in out])

def record_run(run, khz, res):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, 'a') as f:
        for r in res['rows']:
            f.write(json.dumps(dict(run=run, khz=khz, h=res['h'], **r)) + '\n')

def estimate(exclude_run=None, min_n=2, cap_us=250):
    if not os.path.exists(PATH): return {}
    R = [json.loads(l) for l in open(PATH)]
    R = [r for r in R if r['run'] != exclude_run and r.get('host')]
    by_run = {}
    for r in R: by_run.setdefault(r['run'], []).append(r)
    per = {}
    for run, rows in by_run.items():
        m = np.median([x['resid_us'] for x in rows])
        for x in rows:
            v = x['resid_us'] - m
            if abs(v) < cap_us: per.setdefault(x['host'], []).append(v)
    return {k: dict(b_us=float(np.median(v)), n=len(v), mad_us=float(np.median(np.abs(np.array(v) - np.median(v)))))
            for k, v in per.items() if len(v) >= min_n}

def estimate_kalman(exclude_run=None, q_us2_per_h=25.0, r_us=35.0, cap_us=250):
    """mlat-ng fikri: alıcı başına 1B Kalman (durum: sabit gecikme b). Ölçümler zaman sırasıyla işlenir;
    süreç gürültüsü q (µs²/saat) eski bilginin güvenini azaltır. Dönüş: {host: dict(b_us, sd_us, n)}"""
    import datetime as _dt
    if not os.path.exists(PATH): return {}
    R = [json.loads(l) for l in open(PATH)]
    R = list({(r['run'], r['host']): r for r in R if r['run'] != exclude_run and r.get('host')}.values())
    by_run = {}
    for r in R: by_run.setdefault(r['run'], []).append(r)
    def run_time(run):
        m = re.search(r'(\d{8}T\d{6})Z', run)
        return _dt.datetime.strptime(m[1], '%Y%m%dT%H%M%S') if m else _dt.datetime(2000, 1, 1)
    st = {}
    for run in sorted(by_run, key=run_time):
        rows = by_run[run]; m = float(np.median([x['resid_us'] for x in rows])); tr = run_time(run)
        for x in rows:
            z = x['resid_us'] - m
            if abs(z) > cap_us: continue
            k = st.get(x['host'])
            rr = x.get('r_us', r_us)                       # ölçüm türüne göre güven (DCF77 yer dalgası: küçük)
            if k is None:
                st[x['host']] = dict(b=z, P=rr**2, t=tr, n=1); continue
            dt_h = max((tr - k['t']).total_seconds() / 3600, 0)
            P = k['P'] + q_us2_per_h * dt_h
            K = P / (P + rr**2)
            k.update(b=k['b'] + K * (z - k['b']), P=(1 - K) * P, t=tr, n=k['n'] + 1)
    return {h: dict(b_us=v['b'], sd_us=float(np.sqrt(v['P'])), n=v['n']) for h, v in st.items() if v['n'] >= 2 or v['P'] <= 15**2}

def apply(cands, B, ref_host=None):
    """Aday tepelerden alıcı gecikmesini çıkar (referans alıcı göreli zaman tabanı için ref'in biası eklenir)."""
    rb = B.get(ref_host, {}).get('b_us', 0.0) if ref_host else 0.0
    for c in cands:
        b = B.get(c.get('host'), {}).get('b_us')
        if b is None: continue
        for p in c['peaks']: p['t'] -= (b - rb) * 1e-6
        c['bias_us'] = b
        if 'sd_us' in B.get(c.get('host'), {}): c['sig_extra_us'] = B[c['host']]['sd_us']
    return cands
