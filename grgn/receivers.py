"""Alıcı (SDR) dizin envanteri. Her dizin için refresh başına TEK istek; tek tek istasyonlara bağlanılmaz.
Çalıştır: python3 -I grgn/receivers.py [--force]   (python3 -m grgn.receivers de olur; -I ile -m proje kökünü bulamaz)
Çıktı: data_receivers/all_stations.csv, <kaynak>.csv, summary.json; ham yanıtlar data_receivers/raw/."""
import os, re, csv, json, math, time, collections, urllib.request, threading
from datetime import date, datetime, timezone
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data_receivers')
RAW = os.path.join(OUT, 'raw')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
TIMEOUT = 30
COLS = ['name', 'platform', 'url', 'lat', 'lon', 'country', 'freq_range', 'gps_fixes', 'tdoa_capable_flag', 'users_max',
        'source', 'snapshot_date', 'tdoa_class', 'reason']
# id, csv adı, uç nokta, ham dosya, kaynak etiketi (öncelik sırası = dedupe önceliği)
SOURCES = [
    ('kiwisdr', 'kiwisdr_com', 'http://rx.linkfanel.net/kiwisdr_com.js', 'kiwisdr_com.js', 'kiwisdr.com (via rx.linkfanel.net/kiwisdr_com.js)'),
    ('web888', 'web888_rx888', 'https://www.rx-888.com/api/devices', 'rx888.json', 'rx-888.com/api/devices'),
    ('ubersdr', 'ubersdr', 'https://instances.ubersdr.org/api/instances', 'ubersdr.json', 'instances.ubersdr.org/api/instances'),
    ('atlas', 'atlas_shbrg', 'https://sdr.shbrg.nl/api/get_websdrs', 'atlas.json', 'sdr.shbrg.nl/api/get_websdrs (konum=grid merkezi)'),
    ('sdrlist', 'sdrlist_xyz', 'https://sdr-list.xyz/api/v1/receivers', 'sdrlist.json', 'sdr-list.xyz/api/v1/receivers'),
    ('receiverbook', 'receiverbook', 'https://www.receiverbook.de/map', 'receiverbook_map.html', 'receiverbook.de/map'),
]
# Atlananlar (neden): websdr.org liste verisi "izinsiz otomatik sistemde yeniden kullanılamaz" notu taşır;
# rx-tx.info yalnız sayfalı HTML galerisi (JSON/harita API yok, tek istekle alınamaz).
SKIPPED = {'websdr.org': 'liste uç noktası (websdr.ewi.utwente.nl/~~websdrlistk) "izinsiz otomatik kullanım yasak" notu taşıyor; atlandı',
           'rx-tx.info': 'makine-okunur API yok, yalnız sayfalı HTML galeri (çok istek gerekir); atlandı'}
_lock = threading.Lock()

def fnum(x):
    try: return float(x)
    except Exception: return None
def parse_gps(s):
    m = re.match(r'\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)', s or '')
    if not m: return None, None
    la, lo = float(m[1]), float(m[2])
    if abs(la) < 1e-6 and abs(lo) < 1e-6: return None, None
    return la, lo
def grid(g):
    if not g or len(g) < 4: return None, None
    g = g.upper()
    try:
        lo = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2; la = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
        if len(g) >= 6: lo += (ord(g[4]) - 65) / 12 + 1 / 24; la += (ord(g[5]) - 65) / 24 + 1 / 48
        else: lo += 1; la += 0.5
        return round(la, 4), round(lo, 4)
    except Exception: return None, None
def band(b):
    try:
        lo, hi = [float(x) for x in b.split('-')]; return f"{lo/1e6:g}-{hi/1e6:g} MHz"
    except Exception: return b or ''
def key(u):
    if not u: return None
    if '//' not in u: u = 'http://' + u
    p = urlparse(u.lower()); h = (p.hostname or '').removeprefix('www.')
    try: port = p.port or (443 if p.scheme == 'https' else 80)
    except ValueError: return None
    if port in (80, 443): port = ''
    return f"{h}:{port}" if h else None
def hav(a, b, c, d):
    a, b, c, d = map(math.radians, (a, b, c, d)); h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))
def plat_class(sw, active):
    if not active: return 'Kullanılamaz', 'atlas: inaktif'
    if sw in ('KiwiSDR', 'Web-888'): return 'Koşullu', 'atlas listesinde GPS/TDoA bilgisi yok'
    if sw == 'WebSDR': return 'Kullanılamaz', 'klasik WebSDR: yalnız ses, GNSS zamanlaması yok'
    return 'Doğrulanamadı', f'{sw}: IQ mümkün olabilir, GNSS örnek zamanlaması kanıtlı değil'

# ---- ağ ----
def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()

# ---- ayrıştırıcılar: ham bytes -> satır listesi ----
def _mk(snap, **k):
    r = {c: '' for c in COLS}; r.update(k); r['snapshot_date'] = snap; return r

def parse_kiwi(raw, src, snap):
    t = raw.decode('utf-8', 'replace'); rows = []
    kiwi = json.loads(re.sub(r',\s*\]\s*$', '\n]', t[t.index('['):t.rindex(']') + 1].rstrip()))
    for x in kiwi:
        la, lo = parse_gps(x.get('gps')); fm = int(x.get('fixes_min') or 0); fx = int(x.get('fixes') or 0)
        tch = x.get('tdoa_ch', ''); tdoa_ok = tch not in ('', '-1')
        loc = (x.get('loc') or '').split(',')[-1].strip()
        if x.get('status') != 'active' or x.get('offline') != 'no': cls, rs = 'Kullanılamaz', 'offline/inaktif'
        elif la is None: cls, rs = 'Kullanılamaz', 'koordinat yok'
        elif fm > 0 and tdoa_ok: cls, rs = 'Kullanılabilir', f'GPS fixes/min={fm}, tdoa_ch={tch}'
        elif fm > 0: cls, rs = 'Koşullu', f'GPS fix var ({fm}/dk) ama tdoa_ch={tch or "boş"} (TDoA kanalı yok/kapalı)'
        else: cls, rs = 'Koşullu', f'GPS fixes/min=0 (fixes toplam={fx}), tdoa_ch={tch or "boş"}'
        rows.append(_mk(snap, name=x['name'], platform='KiwiSDR', url=x['url'], lat=la or '', lon=lo or '', country=loc, freq_range=band(x.get('bands')),
            gps_fixes=f"{fm}/min;{fx} total", tdoa_capable_flag=('yes' if tdoa_ok else 'no') + f" (tdoa_ch={tch},tdoa_id={x.get('tdoa_id','')})",
            users_max=f"{x.get('users')}/{x.get('users_max')}", source=src, tdoa_class=cls, reason=rs))
    return rows

def parse_web888(raw, src, snap):
    rows = []
    for x in json.loads(raw)['devices']:
        la, lo = parse_gps(x.get('gps')); st = x.get('status')
        c = x['name'].split('|')[-1].split(',')[-1].strip() if '|' in x['name'] and ',' in x['name'] else ''
        if st != 'active': cls, rs = 'Kullanılamaz', f'durum={st}'
        elif la is None: cls, rs = 'Kullanılamaz', 'koordinat yok'
        else: cls, rs = 'Koşullu', 'Web-888 listesinde GPS fix/TDoA alanı yok; koordinat yönetici girişi olabilir'
        rows.append(_mk(snap, name=x['name'], platform='Web-888', url=x['url'], lat=la or '', lon=lo or '', country=c, freq_range=band(x.get('bands')),
            users_max=f"{x.get('users')}/{x.get('max_users')}", source=src, tdoa_class=cls, reason=rs))
    return rows

def parse_ubersdr(raw, src, snap):
    rows = []
    for x in json.loads(raw)['instances']:
        tr = x.get('tuning_range') or {}; fr = ''
        if isinstance(tr, dict):
            a, b = [v for k, v in tr.items() if 'min' in k][:1] or [None], [v for k, v in tr.items() if 'max' in k][:1] or [None]
            if a[0] is not None and b[0] is not None: fr = f"{a[0]/1e6:g}-{b[0]/1e6:g} MHz"
        la, lo = x.get('latitude'), x.get('longitude')
        if not x.get('is_online'): cls, rs = 'Kullanılamaz', 'çevrimdışı'
        elif la in (None, 0) and lo in (None, 0): cls, rs = 'Kullanılamaz', 'koordinat yok'
        else: cls, rs = 'Doğrulanamadı', f"UberSDR IQ modları={x.get('public_iq_modes')}; gps_enabled={x.get('gps_enabled')}, tdoa_enabled={x.get('tdoa_enabled')} (kendi beyanı; GNSS örnek zamanlaması kanıtlı değil)"
        rows.append(_mk(snap, name=x['name'], platform='UberSDR', url=x['public_url'], lat=la if la is not None else '', lon=lo if lo is not None else '',
            country=x.get('country_name') or x.get('country_code') or '', freq_range=fr, gps_fixes='n/a (gps_enabled=%s)' % x.get('gps_enabled'),
            tdoa_capable_flag='tdoa_enabled=%s' % x.get('tdoa_enabled'), users_max=f"{(x.get('max_clients') or 0)-(x.get('available_clients') or 0)}/{x.get('max_clients')}",
            source=src, tdoa_class=cls, reason=rs))
    return rows

def parse_atlas(raw, src, snap):
    rows = []
    for x in json.loads(raw)['receivers']:
        sw = x.get('software') or 'Bilinmiyor'; la, lo = grid(x.get('grid_locator'))
        cls, rs = plat_class(sw, x.get('is_active'))
        if cls != 'Kullanılamaz' and la is None: cls, rs = 'Kullanılamaz', 'koordinat (grid) yok'
        fr = ''
        if x.get('center_frequency') and x.get('bandwidth'):
            c, w = x['center_frequency'], x['bandwidth']; fr = f"{(c-w/2)/1e6:g}-{(c+w/2)/1e6:g} MHz"
        rows.append(_mk(snap, name=x.get('name') or '', platform=sw, url=x.get('url') or '', lat=la or '', lon=lo or '', country=(x.get('country') or '').upper(),
            freq_range=fr, users_max=f"{x.get('users')}/{x.get('max_users')}", source=src, tdoa_class=cls, reason=rs))
    return rows

def parse_sdrlist(raw, src, snap):
    rows = []; d = json.loads(raw)
    for x in d:
        sw = x.get('software') or 'Bilinmiyor'; host = x.get('hostname'); port = x.get('port')
        if not host: continue
        url = 'http://' + host + (f':{port}' if port not in (None, 80, 443, '') else '')
        la, lo = fnum(x.get('lat')), fnum(x.get('lon'))
        if la is None or lo is None: la, lo = grid(x.get('grid_locator'))
        cls, rs = plat_class(sw, True)
        if cls != 'Kullanılamaz' and la is None: cls, rs = 'Kullanılamaz', 'koordinat yok'
        fr = ''
        if x.get('range_end_hz') is not None and x.get('range_start_hz') is not None:
            fr = f"{x['range_start_hz']/1e6:g}-{x['range_end_hz']/1e6:g} MHz"
        rows.append(_mk(snap, name=x.get('name') or '', platform=sw, url=url, lat=la if la is not None else '', lon=lo if lo is not None else '',
            country=x.get('location_country') or '', freq_range=fr, users_max=f"{x.get('users')}/{x.get('max_users')}", source=src, tdoa_class=cls, reason=rs))
    return rows

def parse_receiverbook(raw, src, snap):
    rows = []; s = raw.decode('utf-8', 'replace')
    for x in json.loads(re.search(r'var receivers = (\[.*?\]);\n', s, re.S)[1]):
        lo, la = x['location']['coordinates']
        for r in x.get('receivers', []):
            ty = r.get('type') or 'Bilinmiyor'
            cls, rs = plat_class(ty, True)
            if not r.get('url'): continue
            rows.append(_mk(snap, name=(x.get('label') or '').strip() + ' | ' + re.sub(r'<[^>]+>', ' ', r.get('label') or '')[:80], platform=ty, url=r['url'],
                lat=round(la, 5), lon=round(lo, 5), country=(x.get('label') or '').split(',')[-1].strip(), source=src, tdoa_class=cls, reason=rs))
    return rows

PARSERS = {'kiwisdr': parse_kiwi, 'web888': parse_web888, 'ubersdr': parse_ubersdr, 'atlas': parse_atlas, 'sdrlist': parse_sdrlist, 'receiverbook': parse_receiverbook}

CN = {'DE': 'Germany', 'US': 'United States', 'USA': 'United States', 'UK': 'United Kingdom', 'GB': 'United Kingdom', 'NL': 'Netherlands', 'THE NETHERLANDS': 'Netherlands', 'ES': 'Spain', 'CA': 'Canada', 'FR': 'France', 'IT': 'Italy', 'JP': 'Japan', 'AU': 'Australia', 'NZ': 'New Zealand', 'FI': 'Finland', 'CH': 'Switzerland', 'SE': 'Sweden', 'NO': 'Norway', 'PL': 'Poland', 'CZ': 'Czech Republic', 'AT': 'Austria', 'BE': 'Belgium', 'BR': 'Brazil', 'RU': 'Russia', 'TR': 'Turkey', 'GR': 'Greece', 'HU': 'Hungary', 'RO': 'Romania', 'DK': 'Denmark', 'PT': 'Portugal', 'IE': 'Ireland', 'IN': 'India', 'ZA': 'South Africa', 'AR': 'Argentina', 'UA': 'Ukraine', 'SI': 'Slovenia', 'SK': 'Slovakia', 'BG': 'Bulgaria', 'HR': 'Croatia', 'RS': 'Serbia', 'EE': 'Estonia', 'LV': 'Latvia', 'LT': 'Lithuania', 'CN': 'China', 'KR': 'South Korea', 'MX': 'Mexico', 'CL': 'Chile'}

def merge(rows):
    """Birleştir/tekilleştir: URL anahtarı + Kiwi yakınlık (6 km) kopya düşürme. Dönüş: (out, kaynak_başına_yeni, yakınlıkla_düşen)."""
    pri = [s[4].split(' ')[0].split('/')[0] for s in SOURCES]
    def pr(r): return next(i for i, p in enumerate(pri) if r['source'].startswith(p))
    rows = sorted(rows, key=pr)  # kararlı sıralama
    seen = {}; out = []; also = collections.defaultdict(set)
    for r in rows:
        k = key(r['url'])
        if k is None: out.append(r); continue
        if k in seen:
            o = seen[k]; also[k].add(r['source'].split(' ')[0].split('/')[0])
            for c in ('lat', 'lon', 'country', 'freq_range', 'users_max'):
                if o[c] == '' and r[c] != '': o[c] = r[c]
            continue
        seen[k] = r; out.append(r)
    prim = [r for r in out if r['platform'] == 'KiwiSDR' and 'kiwisdr.com' in r['source'] and r['lat'] != '']
    g = {}
    for r in prim: g.setdefault((round(float(r['lat'])), round(float(r['lon']))), []).append(r)
    out2 = []; dropped = 0
    for r in out:
        if r['platform'] == 'KiwiSDR' and 'kiwisdr.com' not in r['source'] and r['lat'] != '':
            la, lo = float(r['lat']), float(r['lon']); hit = None
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for q in g.get((round(la) + di, round(lo) + dj), []):
                        if hav(la, lo, float(q['lat']), float(q['lon'])) <= 6: hit = q
            if hit:
                dropped += 1; hit['also_in'] = (hit.get('also_in', '') + ';' + r['source'].split('/')[0] + '(yakınlık)').strip(';'); continue
        out2.append(r)
    for r in out2:
        c = (r['country'] or '').strip(); u = c.upper()
        if u in CN: c = CN[u]
        elif c and c.upper() == c and len(c) > 3: c = c.title()
        r['country'] = c
    for k, o in seen.items(): o['also_in'] = ';'.join(x for x in [';'.join(sorted(also[k])), o.get('also_in', '')] if x)
    return out2, dropped

def _write(p, rs):
    cols = COLS + ['also_in']
    with open(p, 'w', newline='', encoding='utf-8') as f:
        wr = csv.DictWriter(f, cols); wr.writeheader()
        for r in rs: wr.writerow({c: r.get(c, '') for c in cols})

def build(force=False):
    """Her kaynak için TEK istek (başarısızsa önbellekteki ham veri), birleştir, CSV + summary.json yaz."""
    os.makedirs(RAW, exist_ok=True)
    snap = date.today().isoformat(); rows = []; status = {}
    for sid, csvname, url, rawname, src in SOURCES:
        rp = os.path.join(RAW, rawname); st = {'url': url, 'fetched_at': None, 'status': None, 'error': None, 'raw_rows': 0}
        raw = None
        try:
            raw = fetch(url)
            tmp = rp + '.tmp'
            with open(tmp, 'wb') as f: f.write(raw)
            os.replace(tmp, rp)
            st['fetched_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds'); st['status'] = 'ok'
        except Exception as e:
            st['error'] = f'{type(e).__name__}: {e}'
            if os.path.exists(rp):
                raw = open(rp, 'rb').read()
                st['fetched_at'] = datetime.fromtimestamp(os.path.getmtime(rp), timezone.utc).isoformat(timespec='seconds'); st['status'] = 'cached'
            else: st['status'] = 'failed'
        sr = []
        if raw is not None:
            try: sr = PARSERS[sid](raw, src, snap)
            except Exception as e:
                st['status'] = 'parse_error'; st['error'] = f'{type(e).__name__}: {e}'
        st['raw_rows'] = len(sr); status[sid] = st
        _write(os.path.join(OUT, csvname + '.csv'), sr)  # birleştirmeden önce ham satırlar
        rows += [dict(r) for r in sr]
    # önceki başarılı tekilleştirmeyi tamamen boş çıktıyla ezme
    if not rows: raise RuntimeError('hiçbir kaynak alınamadı')
    ndedupe = {}
    out, dropped = merge(rows)
    for r in out: ndedupe[r['source']] = ndedupe.get(r['source'], 0) + 1
    for sid, csvname, url, rawname, src in SOURCES: status[sid]['unique_contributed'] = ndedupe.get(src, 0)
    _write(os.path.join(OUT, 'all_stations.csv.tmp'), out); os.replace(os.path.join(OUT, 'all_stations.csv.tmp'), os.path.join(OUT, 'all_stations.csv'))
    pc = collections.defaultdict(collections.Counter)
    for r in out: pc[r['platform']][r['tdoa_class']] += 1
    summary = {'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'snapshot_date': snap,
               'raw_rows': len(rows), 'unique_stations': len(out), 'proximity_dropped_kiwi': dropped,
               'by_class': dict(collections.Counter(r['tdoa_class'] for r in out)),
               'by_platform': dict(collections.Counter(r['platform'] for r in out).most_common()),
               'platform_x_class': {p: dict(c) for p, c in sorted(pc.items(), key=lambda i: -sum(i[1].values()))},
               'sources': status, 'skipped_directories': SKIPPED}
    tmp = os.path.join(OUT, 'summary.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(summary, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(OUT, 'summary.json'))
    return summary

def load_summary():
    try:
        with open(os.path.join(OUT, 'summary.json'), encoding='utf-8') as f: return json.load(f)
    except Exception: return None

def refresh(max_age_s=1800, force=False):
    """max_age_s'den eskiyse (veya yoksa) yeniden çeker. Dönüş: summary dict; taze ise mevcut olan."""
    with _lock:
        s = load_summary()
        if s and not force:
            try:
                age = time.time() - datetime.fromisoformat(s['generated_at']).timestamp()
                if age < max_age_s and os.path.exists(os.path.join(OUT, 'all_stations.csv')): return s
            except Exception: pass
        return build(force)

if __name__ == '__main__':
    import sys
    s = refresh(force='--force' in sys.argv)
    print(json.dumps(s, ensure_ascii=False, indent=1))
