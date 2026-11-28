"""Otomatik doğrulama kampanyası: her ~20 dk'da bir EiBi'den şu an yayında, sahası güvenilir, çevresi alıcılarla
kuşatılmış bir verici seç → scripts/validate.py ile ölç/çöz. Buzzer oturumlarıyla (17–20 UTC :15–:30) çakışmaz.
python3 -I scripts/campaign.py --until 23:30 [--every 20]"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, time, math, json, datetime, subprocess, argparse, os
sys.path.insert(0, (_R + ''))
from grgn import transmitters, select, tdoa

BAD = ('marker', 'navy', 'volmet', 'military', 'meteo', 'fax', 'weather', 'beacon', 'ale ', 'stanag', 'mil ', 'air force', 'pirate', 'numbers', 'unid', 'jammer')
TIME_ST = ('wwv', 'wwvh', 'chu', 'rwm', 'bpm', 'hla', 'yva', 'lol')
ap = argparse.ArgumentParser(); ap.add_argument('--until', default='23:30'); ap.add_argument('--every', type=int, default=20)
a = ap.parse_args()
LOG = (_R + '/data/campaign.log')
recent = {}

def blocked(now):
    return 17 <= now.hour <= 20 and 12 <= now.minute <= 31

def choose(now):
    rows = transmitters.on_air(now)
    best = []
    for r in rows:
        if not (3000 <= r['khz'] <= 18000): continue
        nm = r['station'].lower()
        if any(b in nm for b in BAD): continue
        try:
            end = int(r['end']); hm = now.hour * 100 + now.minute
            if end != 2400 and 0 <= end - hm < 10: continue        # yakında bitiyor
        except ValueError: pass
        key = (r['station'], r['site_name'])
        if time.time() - recent.get(key, 0) < 3 * 3600: continue
        C = select.candidates(r['lat'], r['lon'], 650, 2000, r['khz'])
        sec = {int(c['brg'] // 45) for c in C if c['free'] >= 1}
        if len(sec) < 5 or len(C) < 10: continue
        pri = (2 if any(t in nm for t in TIME_ST) else 0) + (2 if r.get('precise') else 0)
        best.append((pri + len(sec), len(C), r))
    best.sort(key=lambda t: (-t[0], -t[1]))
    return best[0][2] if best else None

def log(msg):
    line = f"{datetime.datetime.utcnow():%H:%M:%S} {msg}"; print(line, flush=True)
    open(LOG, 'a').write(line + '\n')

stop = datetime.datetime.utcnow().replace(hour=int(a.until[:2]), minute=int(a.until[3:]), second=0)
if stop <= datetime.datetime.utcnow(): stop += datetime.timedelta(days=1)
while datetime.datetime.utcnow() < stop:
    now = datetime.datetime.utcnow()
    if blocked(now):
        time.sleep(60); continue
    r = choose(now)
    if not r:
        log('uygun verici yok'); time.sleep(300); continue
    recent[(r['station'], r['site_name'])] = time.time()
    name = ''.join(ch for ch in r['station'].lower() if ch.isalnum())[:10] + str(int(r['khz']))
    log(f"ölçüm: {r['khz']} kHz {r['station']} @ {r['site_name']} ({r['lat']},{r['lon']})")
    p = subprocess.run([sys.executable, '-I', '-W', 'ignore', (_R + '/scripts/validate.py'), '--name', name, '--khz', str(r['khz']),
                        '--lat', str(r['lat']), '--lon', str(r['lon']), '--tx', f"{r['station']}, {r['site_name']}", '--n', '6',
                        '--secs', '60', '--dmin', '650', '--dmax', '2000'], capture_output=True, text=True, timeout=900)
    for l in (p.stdout + p.stderr).splitlines():
        if 'hata' in l or 'Error' in l or 'Traceback' in l: log('   ' + l.strip())
    # bir sonraki tura kadar bekle (blok pencereye denk gelirse blok bekler)
    nxt = now + datetime.timedelta(minutes=a.every)
    while datetime.datetime.utcnow() < nxt: time.sleep(20)
log('kampanya bitti')
