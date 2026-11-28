"""Konumu bilinen yayın vericileri: EiBi kısa dalga çizelgesi + verici sahası koordinatları.
Kaynak: http://www.eibispace.de/dx/ (sked-<sezon>.csv, README.TXT 'Transmitter site codes').
Kullanım: kalibrasyon/doğrulama hedefi seçimi (diferansiyel kalibrasyon için referans)."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import os, re, csv, io, json, time, datetime, urllib.request
import numpy as np

DIR = (_R + '/data_tx')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}

def season(d=None):
    d = d or datetime.date.today()
    # A: son mart pazarı–son ekim pazarı (yaklaşık 1 Nis–31 Eki), B: geri kalan
    if 4 <= d.month <= 10: return f'a{d.year % 100:02d}'
    return f'b{(d.year if d.month >= 11 else d.year - 1) % 100:02d}'

def _fetch(name, max_age=7 * 86400):
    os.makedirs(os.path.join(DIR, 'raw'), exist_ok=True)
    p = os.path.join(DIR, 'raw', name)
    if not os.path.exists(p) or time.time() - os.path.getmtime(p) > max_age:
        try:
            with urllib.request.urlopen(urllib.request.Request('http://www.eibispace.de/dx/' + name, headers=UA), timeout=40) as r:
                open(p, 'wb').write(r.read())
        except Exception:
            if not os.path.exists(p): raise
    return open(p, 'rb').read().decode('latin-1')

_C = re.compile(r"(\d{1,2})([NS])(\d{2})(?:'(\d{2})\")?\s*-\s*(\d{1,3})([EW])(\d{2})(?:'(\d{2})\")?")

def _coord(s):
    m = _C.search(s)
    if not m: return None
    la = int(m[1]) + int(m[3]) / 60 + (int(m[4]) / 3600 if m[4] else 0)
    lo = int(m[5]) + int(m[7]) / 60 + (int(m[8]) / 3600 if m[8] else 0)
    return (-la if m[2] == 'S' else la, -lo if m[6] == 'W' else lo)

def parse_sites(readme):
    """{(ITU, kod): dict(name, lat, lon)}; kod '' = ülkenin ana/tek sahası."""
    a = readme.find('IV) Transmitter site codes.')
    txt = readme[a:]
    end = re.search(r'\n\s*V\)\s', txt)
    txt = txt[:end.start()] if end else txt
    sites, cur = {}, None
    for line in txt.splitlines():
        m = re.match(r'^\s{2,4}([A-Z0-9]{2,4}):\s*(.*)$', line)
        if m:
            cur, rest = m[1], m[2]
        elif cur and re.match(r'^\s{6,}\S', line):
            rest = line.strip()
        else:
            continue
        c = _coord(rest)
        if not c: continue
        mm = re.match(r'^([a-zA-Z0-9]{1,3})-(.+)$', rest)
        if mm and not _C.match(rest):
            code, name = mm[1], mm[2]
        else:
            code, name = '', rest
        name = _C.sub('', name).replace('except:', '').strip(' ,;')
        sites.setdefault((cur, code), dict(name=name, lat=round(c[0], 4), lon=round(c[1], 4)))
    return sites

def parse_sked(text):
    rows = []
    for r in csv.reader(io.StringIO(text), delimiter=';'):
        if len(r) < 9 or not r[0] or r[0].startswith('kHz'): continue
        try: f = float(r[0])
        except ValueError: continue
        t = r[1].split('-')
        if len(t) != 2: continue
        rows.append(dict(khz=f, start=t[0], end=t[1], days=r[2], itu=r[3], station=r[4], lang=r[5], target=r[6],
                         site=r[7].strip(), persist=r[8], dstart=r[9] if len(r) > 9 else '', dstop=r[10] if len(r) > 10 else ''))
    return rows

def resolve(row, sites):
    s = row['site']; itu = row['itu']; code = ''
    if s.startswith('/'):
        m = re.match(r'/([A-Z0-9]{2,4})(?:-(\w+))?', s)
        if m: itu, code = m[1], m[2] or ''
    elif re.fullmatch(r'[a-zA-Z0-9]{1,3}', s or ''):
        code = s
    return sites.get((itu, code)) or (sites.get((itu, '')) if not code else None), itu, code

def kiwi_refs():
    """KiwiSDR TDoA uzantısının referans listesi (jks-prv/KiwiSDR web/extensions/TDoA/refs.cjson): hassas koordinatlar."""
    p = os.path.join(DIR, 'raw', 'kiwi_tdoa_refs.cjson')
    if not os.path.exists(p): return []
    t = open(p).read(); t = re.sub(r'//[^\n]*', '', t); t = re.sub(r',\s*([\]}])', r'\1', t)
    return [x for x in json.loads(t) if isinstance(x, dict) and 'lat' in x]

def build(sez=None):
    sez = sez or season()
    sites = parse_sites(_fetch('README.TXT'))
    sked = parse_sked(_fetch(f'sked-{sez}.csv'))
    out, unres = [], 0
    for r in sked:
        site, itu, code = resolve(r, sites)
        if not site: unres += 1; continue
        out.append({**r, 'site_itu': itu, 'site_code': code, 'site_name': site['name'], 'lat': site['lat'], 'lon': site['lon'], 'precise': False})
    # KiwiSDR referanslarıyla hassaslaştır: frekans ±2 kHz ve 60 km içinde eşleşme
    refs = kiwi_refs()
    from math import radians, sin, cos, asin, sqrt
    def gc(a1, o1, a2, o2):
        p1, p2 = radians(a1), radians(a2); dl = radians(o2 - o1)
        return 12742 * asin(sqrt(min(1, sin((p2 - p1) / 2)**2 + cos(p1) * cos(p2) * sin(dl / 2)**2)))
    for r in out:
        for x in refs:
            if abs(float(x.get('f', -1e9)) - r['khz']) <= 2 and gc(r['lat'], r['lon'], x['lat'], x['lon']) < 60:
                r.update(lat=float(x['lat']), lon=float(x['lon']), precise=True, ref_id=x.get('id')); break
    json.dump(dict(season=sez, n_precise=sum(1 for r in out if r['precise']), n_sites=len(sites), n_sked=len(sked), n_located=len(out), n_unresolved=unres,
                   sites=[dict(itu=k[0], code=k[1], **v) for k, v in sites.items()], sked=out),
              open(os.path.join(DIR, f'eibi_{sez}.json'), 'w'))
    return out, sites

_cache = {}
def load(sez=None):
    sez = sez or season()
    if sez in _cache: return _cache[sez]
    p = os.path.join(DIR, f'eibi_{sez}.json')
    if not os.path.exists(p) or time.time() - os.path.getmtime(p) > 7 * 86400: build(sez)
    _cache[sez] = json.load(open(p)); return _cache[sez]

def _days_ok(days, wd):  # wd: 1=Pzt..7=Paz (EiBi)
    if not days or not re.fullmatch(r'[1-7]+', days): return True
    return str(wd) in days

def on_air(now=None, khz=None, tol=5.0, margin_min=0):
    now = now or datetime.datetime.utcnow()
    D = load(); hm = now.hour * 100 + now.minute; wd = now.isoweekday(); out = []
    for r in D['sked']:
        try: a, b = int(r['start']), int(r['end'])
        except ValueError: continue
        live = (a <= hm < b) if a < b else (hm >= a or hm < b)
        if not live or not _days_ok(r['days'], wd): continue
        if khz is not None and abs(r['khz'] - khz) > tol: continue
        out.append(r)
    return out

def nearest_references(lat, lon, khz=None, now=None, max_km=3000, khz_tol=2500):
    """Hedefe yakın, şu an yayında, frekansı yakın konumu bilinen vericiler (diferansiyel kalibrasyon için)."""
    from . import tdoa
    rows = on_air(now)
    res = []
    for r in rows:
        if r['khz'] < 1600: continue
        d = float(tdoa.gc_km(lat, lon, r['lat'], r['lon']))
        if d > max_km: continue
        if khz is not None and abs(r['khz'] - khz) > khz_tol: continue
        res.append({**r, 'dist_km': round(d)})
    res.sort(key=lambda r: (r['dist_km'], abs(r['khz'] - (khz or r['khz']))))
    return res

if __name__ == '__main__':
    out, sites = build()
    print('sahalar', len(sites), 'konumlu yayın', len(out))
