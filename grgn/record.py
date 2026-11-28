"""Her istasyon için bağımsız, sınırlı denemeli kiwirecorder süreci.
python3 -I grgn/record.py --freq 9996 --name rwm9996 [--at HH:MM] host:port:STATION ..."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import argparse, os, subprocess, sys, time, datetime, json
KR = (_R + '/vendor/kiwiclient/kiwirecorder.py')
DATA = (_R + '/data')

def record(stations, freq, name, tlimit=30, bw=5000, user='grgn-research'):
    stamp = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    d = os.path.join(DATA, f'live_{name}_{stamp}'); os.makedirs(d, exist_ok=True)
    procs = []
    for host, port, st in stations:
        log = open(os.path.join(d, f'{st}.log'), 'w')
        cmd = ['timeout', str(tlimit + 45), sys.executable, KR, '-s', host, '-p', str(port), f'--station={st}',
               '-f', str(freq), '-m', 'iq', '-L', str(-bw), '-H', str(bw), '--kiwi-wav', '--tlimit', str(tlimit),
               '-u', user, '-d', '.', '--connect-retries=2', '--connect-timeout=5', '--busy-retries=1', '--busy-timeout=5',
               '--socket-timeout=10', '--quiet']
        procs.append((st, subprocess.Popen(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT)))
    status = {}
    for st, p in procs:
        rc = p.wait()
        wav = [f for f in os.listdir(d) if f.endswith('_iq.wav') and f'_{st}_' in f]
        size = os.path.getsize(os.path.join(d, wav[0])) if wav else 0
        status[st] = dict(rc=rc, bytes=size, ok=size > 300000)
    try:  # kayıt anındaki iyonosferi sakla
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from grgn import iono
        json.dump(iono.sondes(), open(os.path.join(d, 'iono.json'), 'w'))
    except Exception as e:
        print('iyonosfer kaydedilemedi:', e)
    json.dump(dict(freq=freq, stations=stations, status=status), open(os.path.join(d, 'record.json'), 'w'), indent=1)
    return d, status

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--freq', type=float, required=True); ap.add_argument('--name', required=True)
    ap.add_argument('--at'); ap.add_argument('--tlimit', type=int, default=30); ap.add_argument('st', nargs='+')
    a = ap.parse_args()
    if a.at:
        while datetime.datetime.utcnow().strftime('%H:%M') != a.at: time.sleep(1)
    sts = [(s.split(':')[0], int(s.split(':')[1]), s.split(':')[2]) for s in a.st]
    d, s = record(sts, a.freq, a.name, a.tlimit)
    print(d); [print(k, v) for k, v in s.items()]
