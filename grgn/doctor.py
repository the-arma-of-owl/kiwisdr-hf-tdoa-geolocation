"""Sağlık kontrolü ve güncellik denetimi (agent'ların ilk açılışta çalıştırması için).
python3 -I -m grgn.doctor [--json] [--fix] [--tests] [--upgrade]
Kontroller: bağımlılıklar, veri tazeliği (alıcılar, EiBi sezonu, KiwiSDR referansları, iyonosfer arşivi),
yukarı akış güncellikleri (vendor depoları, PyPI paketleri), doğrulama istatistiği, isteğe bağlı gerileme testleri."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import os, sys, json, time, hashlib, datetime, subprocess, importlib, urllib.request
ROOT = (_R + '')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}

def _get_json(url, timeout=15):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read())

def _age_h(path):
    return (time.time() - os.path.getmtime(path)) / 3600 if os.path.exists(path) else None

def check(fix=False, tests=False, upgrade=False):
    R = []   # (alan, durum: ok|warn|fail, mesaj, düzeltildi?)
    def add(area, status, msg, fixed=False): R.append(dict(area=area, status=status, msg=msg, fixed=fixed))

    # 1) bağımlılıklar
    for mod in ('numpy', 'scipy', 'flask', 'matplotlib'):
        try: importlib.import_module(mod); add('bağımlılık', 'ok', f'{mod} kurulu')
        except Exception: add('bağımlılık', 'fail', f'{mod} eksik (pip install {mod})')
    for mod, why in (('PyIRI', 'küresel iyonosfer modeli'), ('mcp', 'MCP sunucusu')):
        try: importlib.import_module(mod); add('bağımlılık', 'ok', f'{mod} kurulu')
        except Exception: add('bağımlılık', 'warn', f'{mod} yok ({why}); .venv/bin/python ile çalıştırın')

    # 2) veri tazeliği
    sp = os.path.join(ROOT, 'data_receivers', 'summary.json')
    a = _age_h(sp)
    if a is None or a > 2:
        fixed = False
        if fix:
            try:
                sys.path.insert(0, ROOT); from grgn import receivers; receivers.refresh(force=True); fixed = True
            except Exception as e: add('alıcılar', 'fail', f'yenileme hatası: {e}')
        add('alıcılar', 'ok' if fixed else 'warn', f'alıcı listesi {"yok" if a is None else f"{a:.1f} saat eski"}' + (' → yenilendi' if fixed else ''), fixed)
    else: add('alıcılar', 'ok', f'alıcı listesi taze ({a:.1f} saat)')

    sys.path.insert(0, ROOT)
    from grgn import transmitters
    sez = transmitters.season(); ep = os.path.join(ROOT, 'data_tx', f'eibi_{sez}.json')
    if not os.path.exists(ep) or _age_h(ep) > 7 * 24:
        if fix:
            try: transmitters.build(sez); add('vericiler', 'ok', f'EiBi {sez} indirildi/yenilendi', True)
            except Exception as e: add('vericiler', 'fail', f'EiBi {sez} indirilemedi: {e}')
        else: add('vericiler', 'warn', f'EiBi sezonu {sez} eksik ya da 7 günden eski (--fix)')
    else: add('vericiler', 'ok', f'EiBi {sez} güncel ({_age_h(ep):.0f} saat)')

    # KiwiSDR referans listesi: GitHub'daki blob sha ile karşılaştır
    rp = os.path.join(ROOT, 'data_tx', 'raw', 'kiwi_tdoa_refs.cjson')
    try:
        cp = os.path.join(ROOT, 'data', '.doctor_refs_cache.json')
        if os.path.exists(cp) and _age_h(cp) < 6:
            meta = json.load(open(cp))
        else:
            try:   # kimlik doğrulamalı gh (yüksek sınır), yoksa anonim API
                out = subprocess.run(['gh', 'api', 'repos/jks-prv/KiwiSDR/contents/web/extensions/TDoA/refs.cjson'], capture_output=True, text=True, timeout=30)
                meta = json.loads(out.stdout) if out.returncode == 0 else _get_json('https://api.github.com/repos/jks-prv/KiwiSDR/contents/web/extensions/TDoA/refs.cjson')
            except FileNotFoundError:
                meta = _get_json('https://api.github.com/repos/jks-prv/KiwiSDR/contents/web/extensions/TDoA/refs.cjson')
            os.makedirs(os.path.dirname(cp), exist_ok=True); json.dump(meta, open(cp, 'w'))
        local = open(rp, 'rb').read() if os.path.exists(rp) else b''
        lsha = hashlib.sha1(b'blob %d\0' % len(local) + local).hexdigest()
        if lsha != meta['sha']:
            if fix:
                import base64
                open(rp, 'wb').write(base64.b64decode(meta['content'])); transmitters.build(sez)
                add('referanslar', 'ok', 'KiwiSDR refs.cjson güncellendi', True)
            else: add('referanslar', 'warn', 'KiwiSDR refs.cjson yukarı akışta değişmiş (--fix)')
        else: add('referanslar', 'ok', 'KiwiSDR referans listesi güncel')
    except Exception as e: add('referanslar', 'warn', f'GitHub kontrol edilemedi: {e}')

    ap = os.path.join(ROOT, 'data_iono', 'archive')
    newest = max((os.path.getmtime(os.path.join(ap, f)) for f in os.listdir(ap)), default=0) if os.path.isdir(ap) else 0
    if newest and time.time() - newest < 3600: add('iyonosfer', 'ok', f'arşiv taze ({(time.time()-newest)/60:.0f} dk)')
    else: add('iyonosfer', 'warn', 'iyonosfer arşivi 1 saatten eski — scripts/iono_archiver.py çalışmıyor olabilir')

    # 3) yukarı akış: vendor depoları
    for repo in ('kiwiclient', 'TDoA'):
        d = os.path.join(ROOT, 'vendor', repo)
        if not os.path.isdir(d): add('vendor', 'warn', f'{repo} yok'); continue
        try:
            loc = subprocess.run(['git', '-C', d, 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=20).stdout.strip()
            rem = subprocess.run(['git', '-C', d, 'ls-remote', 'origin', 'HEAD'], capture_output=True, text=True, timeout=30).stdout.split()[:1]
            if rem and rem[0] != loc:
                if fix:
                    subprocess.run(['git', '-C', d, 'pull', '--ff-only', '-q'], timeout=120)
                    add('vendor', 'ok', f'{repo} güncellendi (git pull --ff-only)', True)
                else: add('vendor', 'warn', f'{repo} yukarı akışta yeni commit var (--fix)')
            else: add('vendor', 'ok', f'{repo} güncel')
        except Exception as e: add('vendor', 'warn', f'{repo} kontrol edilemedi: {e}')

    # PyPI paket sürümleri
    from importlib import metadata
    for pkg in ('PyIRI', 'mcp', 'numpy', 'scipy', 'flask'):
        try:
            inst = metadata.version(pkg)
            latest = _get_json(f'https://pypi.org/pypi/{pkg}/json')['info']['version']
            if inst != latest:
                if upgrade:
                    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-U', pkg], timeout=600)
                    add('paket', 'ok', f'{pkg} {inst} → {latest} yükseltildi (testleri çalıştırın!)', True)
                else: add('paket', 'warn', f'{pkg} {inst} kurulu, en son {latest} (--upgrade)')
            else: add('paket', 'ok', f'{pkg} {inst} en son sürüm')
        except metadata.PackageNotFoundError: pass
        except Exception as e: add('paket', 'warn', f'{pkg} PyPI kontrolü başarısız: {e}')

    # 4) doğrulama istatistiği
    vp = os.path.join(ROOT, 'data', 'validation.jsonl')
    if os.path.exists(vp):
        rows = {}
        for l in open(vp):
            r = json.loads(l); rows[(r['time'], r['tx'])] = r
        errs = [min((m['err_km'] for m in r['methods'].values() if m.get('err_km') is not None), default=None) for r in rows.values()]
        errs = sorted(e for e in errs if e is not None)
        if errs: add('doğrulama', 'ok', f'{len(errs)} çözülmüş doğrulama ölçümü, medyan en iyi hata {errs[len(errs)//2]:.1f} km')
    else: add('doğrulama', 'warn', 'henüz doğrulama ölçümü yok')

    # 5) gerileme testleri
    if tests:
        p = subprocess.run([sys.executable, '-I', '-W', 'ignore', os.path.join(ROOT, 'tests', 'test_regression.py')], capture_output=True, text=True, timeout=1800)
        add('testler', 'ok' if p.returncode == 0 else 'fail', (p.stdout.strip().splitlines() or ['?'])[-1])
    st = 'fail' if any(r['status'] == 'fail' for r in R) else ('warn' if any(r['status'] == 'warn' and not r['fixed'] for r in R) else 'ok')
    return dict(status=st, time=datetime.datetime.utcnow().isoformat(timespec='seconds') + 'Z', checks=R)

if __name__ == '__main__':
    args = set(sys.argv[1:])
    out = check(fix='--fix' in args, tests='--tests' in args, upgrade='--upgrade' in args)
    if '--json' in args: print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        icon = dict(ok='✓', warn='!', fail='✗')
        for r in out['checks']: print(f"{icon[r['status']]} [{r['area']}] {r['msg']}")
        print('\nGENEL:', out['status'].upper())
    sys.exit(1 if out['status'] == 'fail' else 0)
