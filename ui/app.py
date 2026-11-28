"""GRGN yerel arayüz. Çalıştır: python3 -I ui/app.py  → http://127.0.0.1:8765"""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import os, sys, json, csv, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from flask import Flask, jsonify, request, send_from_directory
from grgn import pipeline, iono, receivers
import threading, time

DATA = os.path.join(ROOT, 'data')
CSV = os.path.join(ROOT, 'data_receivers', 'all_stations.csv')
CSV_OLD = (_R + '/data_receivers/all_stations.csv')
_RCV = {'t': 0, 'busy': False}
def _rcv_bg():
    try: receivers.refresh(1800)
    except Exception: pass
    _RCV['busy'] = False
def _rcv_kick():
    if _RCV['busy'] or time.time() - _RCV['t'] < 1800: return
    _RCV['busy'] = True; _RCV['t'] = time.time()
    threading.Thread(target=_rcv_bg, daemon=True).start()
app = Flask(__name__, static_folder=os.path.join(ROOT, 'ui', 'static'))

@app.get('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')

@app.get('/api/stations')
def stations():
    out = []
    _rcv_kick()
    with open(CSV if os.path.exists(CSV) else CSV_OLD) as f:
        for r in csv.DictReader(f):
            try: la, lo = float(r['lat']), float(r['lon'])
            except ValueError: continue
            out.append(dict(n=r['name'][:80], p=r['platform'], u=r['url'], la=la, lo=lo, c=r['tdoa_class'], g=r['gps_fixes'], m=r['users_max']))
    return jsonify(out)

@app.get('/api/receivers/summary')
def receivers_summary():
    s = receivers.load_summary()
    return jsonify(s if s else {'error': 'özet yok'})

_GIONO = {'t': 0, 'v': None}
@app.get('/api/iono')
def api_iono():
    import time, numpy as np
    if time.time() - _GIONO['t'] > 600 or _GIONO['v'] is None:
        from grgn import globaliono
        G, A = globaliono.snapshot()
        r = lambda a, k=2: np.round(np.nan_to_num(a, nan=0.0), k).tolist()
        _GIONO['v'] = dict(lat=G['lat'].tolist(), lon=G['lon'].tolist(), fof2=r(A['fof2']), hmf2=r(A['hmf2'], 0),
                           muf=r(A['muf3000'], 1), conf=r(A['conf']), f107_eff=A['f107_eff'], ut=G['ut'],
                           sondes=iono.sondes(max_age_h=1.5), space=iono.space_weather())
        _GIONO['t'] = time.time()
    return jsonify(_GIONO['v'])

@app.get('/api/tx/onair')
def tx_onair():
    from grgn import transmitters
    rows = transmitters.on_air()
    sites = {}
    for r in rows:
        k = (r['lat'], r['lon'])
        g = sites.setdefault(k, dict(lat=r['lat'], lon=r['lon'], site=r['site_name'], itu=r['site_itu'], tx=[]))
        g['tx'].append(dict(khz=r['khz'], station=r['station'], lang=r['lang'], target=r['target'], start=r['start'], end=r['end']))
    out = sorted(sites.values(), key=lambda g: -len(g['tx']))
    D = transmitters.load()
    return jsonify(dict(season=D['season'], n_sites=D['n_sites'], n_onair=len(rows), sites=out))

import subprocess, threading, uuid
JOBS = {}
def _spawn(args, label):
    jid = uuid.uuid4().hex[:8]
    p = subprocess.Popen(['python3', '-I', '-W', 'ignore', os.path.join(ROOT, 'scripts', 'validate.py')] + args,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    JOBS[jid] = dict(id=jid, label=label, out=[], done=False, started=__import__('time').time())
    def pump():
        for line in p.stdout: JOBS[jid]['out'].append(line.rstrip())
        p.wait(); JOBS[jid]['done'] = True; JOBS[jid]['rc'] = p.returncode
    threading.Thread(target=pump, daemon=True).start()
    return jid

@app.post('/api/measure')
def measure():
    o = request.get_json(force=True)
    running = [j for j in JOBS.values() if not j['done']]
    if running: return jsonify(error='Bir ölçüm zaten sürüyor', job=running[0]['id']), 409
    name = ''.join(ch for ch in (o.get('station') or 'olcum').lower() if ch.isalnum())[:10] + str(int(float(o['khz'])))
    args = ['--name', name, '--khz', str(o['khz']), '--lat', str(o['lat']), '--lon', str(o['lon']),
            '--tx', f"{o.get('station','')}, {o.get('site','')}", '--n', str(o.get('n', 6)), '--secs', str(o.get('secs', 60)),
            '--dmin', str(o.get('dmin', 650)), '--dmax', str(o.get('dmax', 2000))]
    if o.get('unknown'): args.append('--unknown')
    return jsonify(job=_spawn(args, f"{o['khz']} kHz {o.get('station','')}"))

@app.get('/api/jobs')
def jobs():
    return jsonify([dict(id=j['id'], label=j['label'], done=j['done'], rc=j.get('rc'), tail=j['out'][-6:]) for j in JOBS.values()])

@app.get('/api/validation')
def validation():
    p = os.path.join(ROOT, 'data', 'validation.jsonl'); rows = {}
    if os.path.exists(p):
        for l in open(p):
            r = json.loads(l); rows[(r['time'], r['tx'])] = r        # aynı kaydın son çözümü
    rows = sorted(rows.values(), key=lambda r: r['time'], reverse=True)
    import numpy as np
    summ = {}
    for r in rows:
        for m, v in r['methods'].items():
            if v.get('err_km') is None: continue
            summ.setdefault(m, dict(err=[], inside=[]))['err'].append(v['err_km'])
            if v.get('r95_km'): summ[m]['inside'].append(v['err_km'] <= v['r95_km'])
    S = {m: dict(n=len(v['err']), median_km=float(np.median(v['err'])), p80_km=float(np.quantile(v['err'], .8)),
                 coverage=(float(np.mean(v['inside'])) if v['inside'] else None)) for m, v in summ.items()}
    return jsonify(dict(runs=rows[:60], summary=S))

@app.get('/api/audio/<name>/<station>.wav')
def audio_wav(name, station):
    """Kayıtlı IQ'yu AM olarak çöz, 12 kHz WAV döndür (tarayıcıda dinlemek için)."""
    import io, wave, numpy as np
    from scipy import signal
    from grgn import kiwiwav
    d = os.path.join(DATA, os.path.basename(name))
    f = [x for x in glob.glob(os.path.join(d, '*_iq.wav')) if f'_{os.path.basename(station)}_iq' in x]
    if not f: return jsonify(error='kayıt yok'), 404
    fs, blocks = kiwiwav.read_chunks(f[0])
    z = np.concatenate([b[1] for b in blocks]) if blocks else np.zeros(1, complex)
    a = np.abs(z); a = a - np.median(a)
    sos = signal.butter(4, [100, min(4000, 0.45 * fs)], 'bandpass', fs=fs, output='sos'); a = signal.sosfiltfilt(sos, a)
    a = a / (np.percentile(np.abs(a), 99.5) + 1e-12) * 0.6
    pcm = (np.clip(a, -1, 1) * 32767).astype('<i2')
    buf = io.BytesIO(); w = wave.open(buf, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(round(fs))); w.writeframes(pcm.tobytes()); w.close()
    from flask import Response
    return Response(buf.getvalue(), mimetype='audio/wav')

@app.get('/api/listen')
def listen():
    """Canlı dinleme: hedefe 300–1500 km uzakta, GPS'i sağlam, boş yeri olan bir Kiwi'nin web arayüzü bağlantısı."""
    from grgn import select
    khz = float(request.args['khz']); lat = float(request.args['lat']); lon = float(request.args['lon'])
    mode = request.args.get('mode', 'am')
    C = sorted([c for c in select.candidates(lat, lon, 300, 1500, khz) if c['free'] >= 1], key=lambda c: (-c['score'], c['dist']))
    if not C: return jsonify(error='uygun alıcı yok'), 404
    c = C[0]
    return jsonify(url=f"http://{c['host']}:{c['port']}/?f={khz:g}{mode}", name=c['name'], dist_km=round(c['dist']))

_DOC = {'v': None, 'running': False}
def _run_doctor():
    _DOC['running'] = True
    try:
        from grgn import doctor
        _DOC['v'] = doctor.check(fix=False, tests=False)
    except Exception as e:
        _DOC['v'] = dict(status='fail', checks=[dict(area='doctor', status='fail', msg=str(e))])
    _DOC['running'] = False

@app.get('/api/doctor')
def api_doctor():
    if request.args.get('rerun') == '1' and not _DOC['running']:
        threading.Thread(target=_run_doctor, daemon=True).start()
    return jsonify(dict(running=_DOC['running'], result=_DOC['v']))

# ---- canlı dinleme katmanı ----
from grgn import live as _live

@app.post('/api/live/start')
def live_start():
    o = request.get_json(force=True); khz = float(o['khz']); mode = o.get('mode', 'am')
    host, port, name = o.get('host'), o.get('port'), o.get('name', '')
    if host and ':' in host and not port: host, port = host.split(':')
    fb = []
    if not host:   # bölgeye göre alıcı seç (ilk 3 aday; ses gelmezse sıradakine geçilir)
        from grgn import select
        C = sorted([c for c in select.candidates(float(o['lat']), float(o['lon']), float(o.get('dmin', 200)), float(o.get('dmax', 1500)), khz)
                    if c['free'] >= 2], key=lambda c: (-c['score'], -min(c['free'], 4), c['dist']))
        if not C: return jsonify(error='uygun alıcı yok'), 404
        host, port, name = C[0]['host'], C[0]['port'], C[0]['name']
        fb = [(c['host'], c['port'], c['name']) for c in C[1:3]]
    info = _live.SESSION.start(host, int(port or 8073), khz, mode, name, fallbacks=fb)
    for k in o.get('decoders', []): _live.SESSION.set_decoder(k, True)
    return jsonify(info)

@app.post('/api/live/stop')
def live_stop():
    _live.SESSION.stop(); return jsonify(ok=True)

@app.post('/api/live/decoder')
def live_decoder():
    o = request.get_json(force=True); _live.SESSION.set_decoder(o['key'], bool(o['on'])); return jsonify(_live.SESSION.status())

@app.post('/api/live/record')
def live_record():
    o = request.get_json(force=True); _live.SESSION.record(bool(o['on'])); return jsonify(_live.SESSION.status())

@app.get('/api/live/status')
def live_status():
    return jsonify(_live.SESSION.status())

@app.get('/api/live/stream.wav')
def live_stream():
    from flask import Response
    q = _live.SESSION.listen_queue(); fs = _live.SESSION.fs
    def gen():
        try:
            yield _live._wav_header(int(fs))
            while True:
                b = q.get()
                if b is None: break
                yield b
        finally:                                   # tarayıcı kapanınca kuyruğu bırak
            try: _live.SESSION.listeners.remove(q)
            except ValueError: pass
    return Response(gen(), mimetype='audio/wav', headers={'Cache-Control': 'no-cache'})

@app.get('/api/recordings')
def recordings():
    d = _live.AUDIO_DIR; os.makedirs(d, exist_ok=True)
    out = []
    for f in sorted(os.listdir(d), reverse=True):
        if f.endswith('.wav'):
            st = os.stat(os.path.join(d, f)); out.append(dict(file=f, kb=round(st.st_size / 1024), mtime=int(st.st_mtime)))
    return jsonify(out)

@app.get('/api/recordings/<f>')
def recording_file(f):
    return send_from_directory(_live.AUDIO_DIR, os.path.basename(f))

@app.post('/api/recordings/<f>/decode')
def recording_decode(f):
    key = request.get_json(force=True).get('key', 'cw')
    if key not in _live.DECODERS: return jsonify(error='bilinmeyen çözücü'), 400
    return jsonify(text=_live.decode_file(os.path.join(_live.AUDIO_DIR, os.path.basename(f)), key))

@app.get('/api/coverage')
def api_coverage():
    p = os.path.join(ROOT, 'data_receivers', 'coverage.json')
    if not os.path.exists(p) or time.time() - os.path.getmtime(p) > 6 * 3600:
        from grgn import coverage; coverage.build()
    return send_from_directory(os.path.dirname(p), 'coverage.json')

@app.get('/api/runs')
def runs():
    out = []
    for d in sorted(glob.glob(os.path.join(DATA, '*')), reverse=True):
        if not glob.glob(os.path.join(d, '*_iq.wav')): continue
        if glob.glob(os.path.join(d, '*.log')) and not os.path.exists(os.path.join(d, 'record.json')): continue  # kayıt sürüyor
        r = dict(name=os.path.basename(d), n=len(glob.glob(os.path.join(d, '*_iq.wav'))))
        p = os.path.join(d, 'result_ui.json')
        if os.path.exists(p):
            j = json.load(open(p)); r['err'] = [s.get('err_km') for s in j.get('solutions', [])]
        out.append(r)
    return jsonify(out)

@app.get('/api/run/<name>')
def run(name):
    d = os.path.join(DATA, os.path.basename(name)); p = os.path.join(d, 'result_ui.json')
    if os.path.exists(p) and request.args.get('fresh') != '1':
        o = json.load(open(p))
    else:
        o = solve_dir(d).get_json()
    rj = os.path.join(d, 'record.json')
    if os.path.exists(rj):
        R = json.load(open(rj)); hm = {s_: f'{h_}:{p_}' for h_, p_, s_ in R['stations']}
        for st_ in o.get('stations', []): st_['host'] = hm.get(st_['name'])
        o['khz'] = R.get('freq')
    return jsonify(o)

@app.post('/api/solve/<name>')
def solve(name):
    return solve_dir(os.path.join(DATA, os.path.basename(name)), request.get_json(silent=True) or {})

def solve_dir(d, o=None):
    o = o or {}
    bp = tuple(o.get('bp', (20, 1000)))
    rj = os.path.join(d, 'record.json')
    freq = json.load(open(rj))['freq'] if os.path.exists(rj) else (77.5 if 'dcf77' in d.lower() else 10000)
    is_hf = freq > 2000
    ij = os.path.join(d, 'iono.json')
    sd = json.load(open(ij)) if os.path.exists(ij) else None
    res = pipeline.solve(d, iono_sd=sd if is_hf else None, bp=bp, maxlag=float(o.get('maxlag', 0.012 if is_hf else 0.006)),
                         qmin=float(o.get('qmin', 0 if is_hf else 5)), sky=bool(o.get('sky', is_hf)),
                         env=(800,) if is_hf else None)
    return jsonify(res)

if __name__ == '__main__':
    threading.Thread(target=_run_doctor, daemon=True).start()   # açılışta sağlık/güncellik kontrolü
    app.run('127.0.0.1', 8765, debug=False)
