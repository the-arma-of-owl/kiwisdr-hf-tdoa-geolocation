"""KiwiSDR dizin meta verisi (kiwisdr.com listesi): sürüm, mod (rx8=12 kHz, rx3=20.25 kHz), GPS sağlığı."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import json, re, os
RAW = (_R + '/data_receivers/raw/kiwisdr_com.js')
_cache = None

def _hp(url):
    m = re.match(r'https?://([^/:]+)(?::(\d+))?', url or '')
    return f"{m[1]}:{m[2] or 8073}" if m else None

def load():
    global _cache
    if _cache is not None: return _cache
    _cache = {}
    if not os.path.exists(RAW): return _cache
    t = open(RAW, encoding='utf-8', errors='replace').read()
    for blk in re.findall(r'\{[^{}]*\}', t):
        f = dict(re.findall(r'"(\w+)"\s*:\s*"([^"]*)"', blk))
        k = _hp(f.get('url'))
        if not k: continue
        def num(x):
            try: return float(x)
            except (TypeError, ValueError): return 0.0
        mode = f.get('mode', '')
        _cache[k] = dict(sw=f.get('sw_version', ''), hw=f.get('sdr_hw', '').split(' v')[0], mode=mode,
                         wide=mode.startswith('rx3'), fixes_min=num(f.get('fixes_min')), gps_good=num(f.get('gps_good')),
                         fixes_hour=num(f.get('fixes_hour')))
    return _cache

def timing_sigma_us(hostport):
    """GPS sağlığına göre ek zaman belirsizliği (µs): seyrek çözüm → saat ekstrapolasyonu → daha büyük hata."""
    m = load().get(hostport)
    if not m: return 20.0
    fm = m['fixes_min']
    if fm >= 20: return 0.0
    if fm >= 5: return 10.0
    if fm > 0: return 25.0
    return 40.0
