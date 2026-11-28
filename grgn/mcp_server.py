"""GRGN MCP sunucusu: AI istemcilerinin (Claude Code vb.) sistemi araç olarak kullanması için.
Çalıştır: bin/grgn mcp   (stdio). Kurallar AGENTS.md'de: ölçüm başına ≤6 Kiwi, kişileri hedefleme yok."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, os, json, glob, subprocess
ROOT = (_R + ''); sys.path.insert(0, ROOT)
from mcp.server.mcpserver import MCPServer

srv = MCPServer('grgn', instructions=(
    'GRGN: halka açık KiwiSDR ağıyla HF verici konumlama. Önce `doctor` çalıştır. '
    'Bilinen vericiyle doğrulama: `validate`; bilinmeyen sinyal: `locate`. '
    'Kurallar: ölçüm başına en fazla 6 alıcı (sistem uyar), özel kişileri/korsan amatörleri konumlama yapma, '
    'sonuçları hata ve %95 güven alanıyla birlikte raporla.'))

def _run(args, timeout=1800):
    p = subprocess.run([os.path.join(ROOT, '.venv/bin/python'), '-I', '-W', 'ignore'] + args, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    return (p.stdout + p.stderr)[-6000:]

@srv.tool(description='Sağlık ve güncellik kontrolü. fix=True eski verileri yeniler, tests=True gerileme testlerini çalıştırır.')
def doctor(fix: bool = False, tests: bool = False) -> dict:
    from grgn import doctor as d
    return d.check(fix=fix, tests=tests)

@srv.tool(description='Şu an yayında olan, konumu bilinen vericiler (EiBi + KiwiSDR referansları). khz verilirse ±tol kHz içinde.')
def onair(khz: float | None = None, tol: float = 3.0, limit: int = 50) -> list:
    from grgn import transmitters as T
    rows = T.on_air(khz=khz, tol=tol) if khz else T.on_air()
    return [{k: r[k] for k in ('khz', 'station', 'site_name', 'lat', 'lon', 'start', 'end', 'precise') if k in r} for r in rows[:limit]]

@srv.tool(description='Bilinen bir vericiyi ölç (6 KiwiSDR, 60 s kayıt) ve tüm yöntemlerle çöz; hata ve %95 yarıçapı döner. ~3-6 dk sürer.')
def validate(name: str, khz: float, lat: float, lon: float, tx: str = '') -> str:
    return _run(['scripts/validate.py', '--name', name, '--khz', str(khz), '--lat', str(lat), '--lon', str(lon), '--tx', tx or name])

@srv.tool(description='Konumu bilinmeyen bir HF sinyali için konum bul. lat/lon = yaklaşık bölge (alıcı seçimi için). Özel kişileri hedefleme.')
def locate(name: str, khz: float, lat: float, lon: float) -> str:
    return _run(['scripts/validate.py', '--unknown', '--name', name, '--khz', str(khz), '--lat', str(lat), '--lon', str(lon), '--dmin', '300', '--dmax', '2200'])

@srv.tool(description='Kayıt listesi (data/live_*), en yenisi önce.')
def runs(limit: int = 30) -> list:
    return [os.path.basename(d) for d in sorted(glob.glob(os.path.join(ROOT, 'data', 'live_*')), reverse=True)[:limit]]

@srv.tool(description='Bir kaydın çözümü (istasyonlar, çiftler, çözümler, belirsizlik).')
def run_result(name: str) -> dict:
    from grgn import pipeline
    d = os.path.join(ROOT, 'data', os.path.basename(name))
    p = os.path.join(d, 'result_ui.json')
    o = json.load(open(p)) if os.path.exists(p) else pipeline.solve(d, sky=True, env=(800,), qmin=0)
    for k in ('pairs',): o.pop(k, None)
    for s in o.get('solutions', []): s.pop('assign', None)
    o.pop('heat', None)
    return o

@srv.tool(description='Doğrulama istatistiği: yöntem başına n, medyan hata, %80 hata, güven alanı kapsama oranı.')
def validation_summary() -> dict:
    import numpy as np
    rows = {}
    p = os.path.join(ROOT, 'data', 'validation.jsonl')
    if os.path.exists(p):
        for l in open(p):
            r = json.loads(l); rows[(r['time'], r['tx'])] = r
    S = {}
    for r in rows.values():
        for m, v in r['methods'].items():
            if v.get('err_km') is None: continue
            S.setdefault(m, []).append((v['err_km'], v.get('r95_km')))
    return {m: dict(n=len(v), median_km=float(np.median([e for e, _ in v])), p80_km=float(np.quantile([e for e, _ in v], .8)),
                    coverage=float(np.mean([e <= r for e, r in v if r])) if any(r for _, r in v) else None) for m, v in S.items()}

@srv.tool(description='Kıyas: bilinen kayıtları yeniden çöz (kod değişikliğinden önce/sonra çalıştır).')
def benchmark(tag: str = 'mcp') -> str:
    return _run(['scripts/benchmark.py', '--joint', '--bias', '--hprior', '--fast', '--tag', tag], timeout=3600)

@srv.tool(description='Bir frekansı canlı dinle ve çöz (tek Kiwi). decoders: cw, rtty, aprs, eas, dtmf (kişisel mesaj çözücüleri yok). '
                      'host verilmezse lat/lon çevresinden alıcı seçilir. seconds ≤ 180. record=True ise WAV kaydeder.')
def listen_decode(khz: float, mode: str = 'am', decoders: list[str] | None = None, lat: float | None = None, lon: float | None = None,
                  host: str | None = None, port: int = 8073, seconds: int = 60, record: bool = False) -> dict:
    import time
    from grgn import live, select
    seconds = max(10, min(int(seconds), 180))
    fb = []
    if not host:
        C = sorted([c for c in select.candidates(lat, lon, 200, 1500, khz) if c['free'] >= 2], key=lambda c: (-c['score'], c['dist']))
        if not C: return dict(error='uygun alıcı yok')
        host, port = C[0]['host'], C[0]['port']; fb = [(c['host'], c['port'], c['name']) for c in C[1:3]]
    S = live.SESSION; S.start(host, port, khz, mode, fallbacks=fb)
    for k in decoders or []: S.set_decoder(k, True)
    t0 = time.time()
    while time.time() - t0 < 40 and not any('bağlandı' in t for _, t in S.text): time.sleep(1)
    if record: S.record(True)
    time.sleep(seconds)
    st = S.status(); S.stop()
    return dict(info=st['info'], tones=st['tones'], recording=st['recording'], text=[f"[{x['k']}] {x['t']}" for x in st['text']])

if __name__ == '__main__':
    srv.run('stdio')
