"""Canlı iyonosfer: GIRO iyonosondaları (prop.kc2g.com/api/stations.json) + NOAA SWPC (Kp, F10.7).
Ölçümler ters-mesafe ağırlıklı (IDW) olarak enterpole edilir."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import json, os, time, datetime, urllib.request
import numpy as np

CACHE = (_R + '/data_iono')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}
SRC = {'stations': 'https://prop.kc2g.com/api/stations.json',
       'kp': 'https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json',
       'f107': 'https://services.swpc.noaa.gov/json/f107_cm_flux.json'}

def _get(key, max_age=600):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + '.json')
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < max_age:
        return json.load(open(p))
    try:
        with urllib.request.urlopen(urllib.request.Request(SRC[key], headers=UA), timeout=20) as r:
            data = json.loads(r.read())
        json.dump(data, open(p, 'w'))
        return data
    except Exception:
        return json.load(open(p)) if os.path.exists(p) else []

def _parse_t(s):
    return datetime.datetime.fromisoformat(s.replace('Z', '')) if s else None

def sondes(at=None, max_age_h=2.0):
    """at: UTC datetime (varsayılan şimdi). Zamana en yakın taze ölçümler."""
    at = at or datetime.datetime.utcnow()
    out = []
    for x in _get('stations'):
        t = _parse_t(x.get('time'))
        if not t or abs((at - t).total_seconds()) > max_age_h * 3600: continue
        s = x['station']; la = float(s['latitude']); lo = float(s['longitude']); lo = lo - 360 if lo > 180 else lo
        cs = x.get('cs')
        if cs is not None and 0 <= cs < 25: continue  # düşük güvenli otomatik ölçekleme
        out.append(dict(name=s['name'], code=s.get('code'), lat=la, lon=lo, time=x['time'],
                        fof2=x.get('fof2'), hmf2=x.get('hmf2'), mufd=x.get('mufd'), tec=x.get('tec'), cs=cs))
    return out

def space_weather():
    kp = _get('kp'); f = _get('f107')
    kp_last = kp[-1] if isinstance(kp, list) and kp and isinstance(kp[-1], dict) else None
    if isinstance(kp, list) and kp and isinstance(kp[0], list):  # eski biçim (başlık satırı)
        kp_last = dict(zip(kp[0], kp[-1]))
    f_last = max(f, key=lambda r: r.get('time_tag') or '') if isinstance(f, list) and f else None
    return dict(kp=kp_last, f107=f_last)

def _gc(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2); dl = np.radians(np.asarray(lon2) - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6371 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))

def idw(lat, lon, sd, field, power=2, max_km=2500, default=None):
    pts = [s for s in sd if s.get(field) is not None]
    if not pts: return default
    la = np.array([s['lat'] for s in pts]); lo = np.array([s['lon'] for s in pts]); v = np.array([s[field] for s in pts], float)
    d = _gc(lat, lon, la, lo)
    if d.min() < 1: return float(v[d.argmin()])
    m = d < max_km
    if not m.any(): return default
    w = 1 / d[m] ** power
    return float((w * v[m]).sum() / w.sum())

def grid(sd, box=(30, 75, -15, 60), step=3.0, max_km=1500):
    cells = []
    for la in np.arange(box[0], box[1], step):
        for lo in np.arange(box[2], box[3], step):
            c = (la + step / 2, lo + step / 2)
            f = idw(*c, sd, 'fof2', max_km=max_km); h = idw(*c, sd, 'hmf2', max_km=max_km)
            if f is not None and h is not None:
                cells.append(dict(s=float(la), w=float(lo), n=float(la + step), e=float(lo + step), fof2=round(f, 2), hmf2=round(h, 1)))
    return cells

def sondes_at(when, archive=(_R + '/data_iono/archive'), max_dt_min=40):
    """Arşivden verilen ana en yakın iyonosfer anlık görüntüsü (yoksa canlı)."""
    import glob
    best = None
    for p in glob.glob(os.path.join(archive, '*.json')):
        t = datetime.datetime.strptime(os.path.basename(p)[:13], '%Y%m%dT%H%M')
        dt = abs((t - when).total_seconds()) / 60
        if dt <= max_dt_min and (best is None or dt < best[0]): best = (dt, p)
    return json.load(open(best[1]))['sondes'] if best else sondes(at=when)


def h_prior_for(run_dir, stations, sigma=40.0, max_km=2500):
    """Kayıt anındaki iyonosondalardan etkin ayna yüksekliği ön bilgisi: alıcılar çevresindeki medyan hmF2.
    Kaynak sırası: kayıt klasöründeki iono.json → arşiv (kayıt saatine en yakın) → canlı."""
    import re as _re
    p = os.path.join(run_dir, 'iono.json')
    if os.path.exists(p):
        sd = json.load(open(p))
    else:
        m = _re.search(r'(\d{8}T\d{6})Z', run_dir)
        when = datetime.datetime.strptime(m[1], '%Y%m%dT%H%M%S') if m else datetime.datetime.utcnow()
        sd = sondes_at(when)
    la = np.mean([s[0] for s in stations]); lo = np.mean([s[1] for s in stations])
    h = [x['hmf2'] for x in sd if x.get('hmf2') and _gc(la, lo, x['lat'], x['lon']) < max_km]
    if len(h) < 2:
        h = [x['hmf2'] for x in sd if x.get('hmf2') and _gc(la, lo, x['lat'], x['lon']) < 2 * max_km]
    return (float(np.median(h)), sigma) if h else None
