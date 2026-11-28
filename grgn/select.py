"""Hedef çevresinde TDoA için alıcı seçimi: yön çeşitliliği + mesafe + boş yer + kalite geçmişi."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import csv, json, math, os, re
from . import tdoa
ROOT = (_R + '')
QUAL = os.path.join(ROOT, 'data', 'station_quality.json')
REST_S = 45 * 60   # bir Kiwi en fazla 45 dakikada bir ölçüme katılır (yükü yay)

def quality():
    return json.load(open(QUAL)) if os.path.exists(QUAL) else {}

def _hostport(url):
    m = re.match(r'https?://([^/:]+)(?::(\d+))?', url or '')
    return (m[1], int(m[2] or 8073)) if m else (None, None)

def _free(users_max):
    m = re.match(r'(\d+)/(\d+)', users_max or '')
    return (int(m[2]) - int(m[1])) if m else 1

def candidates(lat, lon, dmin=150, dmax=2500, khz=None):
    Q = quality(); out = []
    for x in csv.DictReader(open(os.path.join(ROOT, 'data_receivers', 'all_stations.csv'))):
        if x['tdoa_class'] != 'Kullanılabilir': continue
        try: la, lo = float(x['lat']), float(x['lon'])
        except ValueError: continue
        d = float(tdoa.gc_km(lat, lon, la, lo))
        if not (dmin <= d <= dmax): continue
        if khz is not None and x['freq_range'] and re.match(r'([\d.]+)\s*-\s*([\d.]+)\s*MHz', x['freq_range']):
            a, b = map(float, re.match(r'([\d.]+)\s*-\s*([\d.]+)\s*MHz', x['freq_range']).groups())
            if not (a * 1000 - 1 <= khz <= b * 1000 + 1): continue
        if 'airband' in x['name'].lower(): continue
        host, port = _hostport(x['url'])
        if not host: continue
        q = Q.get(f'{host}:{port}', {})
        if q.get('bad', 0) >= 2 and q.get('bad', 0) > q.get('good', 0): continue   # kötü sicil
        import time as _t
        if _t.time() - q.get('last_used', 0) < REST_S: continue                    # dinlenme: aynı Kiwi'ye sık bağlanma
        from . import kiwimeta
        km = kiwimeta.load().get(f'{host}:{port}', {})
        sw = km.get('sw', '')
        mv = re.search(r'v1\.(\d+)', sw)
        if mv and int(mv[1]) < 900: continue              # 2024 öncesi zamanlama kodu (CIC/TDoA düzeltmesi öncesi)
        gps_bonus = 1.0 if km.get('fixes_min', 0) >= 20 else (0.0 if km.get('fixes_min', 0) > 0 else -1.0)
        brg = (math.degrees(math.atan2(math.radians(lo - lon) * math.cos(math.radians(lat)), math.radians(la - lat)))) % 360
        out.append(dict(host=host, port=port, name=x['name'], lat=la, lon=lo, dist=d, brg=brg, free=_free(x['users_max']),
                        score=q.get('good', 0) - 2 * q.get('bad', 0) + gps_bonus - (0.5 if km.get('wide') else 0)))
    return out

def pick(lat, lon, n=12, khz=None, dmin=150, dmax=2500, min_sep_km=60):
    """Yön sektörlerine dağıtarak seç; aynı yerdeki (min_sep_km) alıcılardan biri."""
    C = [c for c in candidates(lat, lon, dmin, dmax, khz) if c['free'] >= 1]
    C.sort(key=lambda c: (-c['score'], -min(c['free'], 3), c['dist']))
    chosen = []
    sectors = 8
    for rnd in range(4):
        for s in range(sectors):
            if len(chosen) >= n: break
            for c in C:
                if int(c['brg'] // (360 / sectors)) != s or c in chosen: continue
                if any(tdoa.gc_km(c['lat'], c['lon'], o['lat'], o['lon']) < min_sep_km for o in chosen): continue
                # her turda sektör başına bir tane; ilk turda yakın-orta, sonra uzak
                chosen.append(c); break
    for c in chosen:
        base = re.sub(r'[^A-Za-z0-9]+', '', c['name'].split('|')[-1].split(',')[0])[:14] or c['host'].split('.')[0]
        c['station'] = f"S{int(c['brg']//45)}_{base}"
    return chosen

def update_quality(results):
    """results: {host:port: 'good'|'bad'}"""
    Q = quality()
    import time as _t
    for k, v in results.items():
        e = Q.setdefault(k, {'good': 0, 'bad': 0}); e[v] += 1; e['last_used'] = _t.time()
    os.makedirs(os.path.dirname(QUAL), exist_ok=True)
    json.dump(Q, open(QUAL, 'w'), indent=1)

# ---- GDOP tabanlı seçim: beklenen konum kovaryansını en küçükleyen alıcılar ----
def _jac_row(lat, lon, c, h=250.0, sigma_us=40.0):
    """t = T0 + P(d)/c ; ∂t/∂(kuzey_km, doğu_km, T0). dP/dd: ayna modeli, en az sekmeli geçerli yol."""
    from . import hfloc
    d = c['dist']; n = 1
    while n < 4 and hfloc.elev_deg(d, h, n) < 3: n += 1
    eps = 1.0
    dPdd = (hfloc.path_km(d + eps, h, n) - hfloc.path_km(d - eps, h, n)) / (2 * eps)
    # alıcıdan vericiye birim vektör (verici kayınca d artar → +u yönü)
    b = math.radians(c['brg'])                     # vericiden alıcıya kerteriz
    un, ue = -math.cos(b), -math.sin(b)            # alıcıdan vericiye
    k = dPdd / tdoa.C * 1e6 / sigma_us             # µs/km, σ ile normalize
    return [k * un, k * ue, 1.0 / sigma_us * 1.0], n

def expected_err_km(lat, lon, chosen, h=250.0):
    import numpy as np
    if len(chosen) < 4: return float('inf')
    J = np.array([_jac_row(lat, lon, c, h)[0] for c in chosen])
    F = J.T @ J + np.diag([1e-6, 1e-6, 1e-6])
    cov = np.linalg.inv(F)
    return float(np.sqrt(cov[0, 0] + cov[1, 1]))     # 1σ yatay konum hatası (km)

def pick_gdop(lat, lon, n=6, khz=None, dmin=400, dmax=2600, h=250.0, min_sep_km=80):
    import numpy as np
    C = [c for c in candidates(lat, lon, dmin, dmax, khz) if c['free'] >= 1]
    C.sort(key=lambda c: (-c['score'], c['dist']))
    chosen = []
    # tohum: kerterizce en ayrık 3 alıcı (ters matris için)
    for s in range(0, 360, 120):
        best = min((c for c in C if c not in chosen and all(tdoa.gc_km(c['lat'], c['lon'], o['lat'], o['lon']) > min_sep_km for o in chosen)),
                   key=lambda c: min(abs(((c['brg'] - s + 180) % 360) - 180), 999), default=None)
        if best: chosen.append(best)
    while len(chosen) < n:
        best, be = None, float('inf')
        for c in C:
            if c in chosen or any(tdoa.gc_km(c['lat'], c['lon'], o['lat'], o['lon']) < min_sep_km for o in chosen): continue
            e = expected_err_km(lat, lon, chosen + [c], h) if len(chosen) >= 3 else 0
            e -= 0.5 * c['score']                       # iyi sicilli alıcıya küçük öncelik
            if e < be: best, be = c, e
        if best is None: break
        chosen.append(best)
    for c in chosen:
        base = re.sub(r'[^A-Za-z0-9]+', '', c['name'].split('|')[-1].split(',')[0])[:14] or c['host'].split('.')[0]
        c['station'] = f"S{int(c['brg']//45)}_{base}"
    return chosen
