"""İyonosferik kararlılık (HamSCI TID fikri): kayıt içinde varış anının kayması.
Kayıt 3 parçaya bölünür, her parçada varış anı ayrı ölçülür; parçalar arası standart sapma = titreşim (µs).
Titreşimli alıcıların σ'sı büyütülür; çoğunluk titreşimliyse ölçüm 'iyonosfer dalgalı' işaretlenir."""
import numpy as np
from . import hfloc, audiotdoa

def _slice(d, a, b):
    n = len(d['z']); i0, i1 = int(a * n), int(b * n)
    return {**d, 'z': d['z'][i0:i1], 't': d['t'][i0:i1]}

def pulse_jitter(d, period, search=None, parts=3):
    ts = []
    for k in range(parts):
        x = _slice(d, k / parts, (k + 1) / parts)
        pk, snr = hfloc.mode_peaks(x, period=period, rel=0.18, search=search)
        if pk and snr > 8: ts.append(pk[0]['t'])
    if len(ts) < 2: return None
    ts = np.array(ts); ts = ts[0] + ((ts - ts[0] + period / 2) % period - period / 2)
    return float(np.std(ts) * 1e6)

def audio_jitter(st, data, ref, parts=3):
    """Her alıcı için referansa göre GCC gecikmesinin parçalar arası sapması (µs)."""
    g = audiotdoa.common_grid(data)
    X = [np.interp(g, x['t'], audiotdoa.audio(x)) for x in data]
    n = len(g); out = {}
    for i, (la, lo, nm) in enumerate(st):
        if i == ref: out[nm] = 0.0; continue
        base = 0.03
        lags = []
        for k in range(parts):
            a, b = int(k * n / parts), int((k + 1) * n / parts)
            ll, rr = audiotdoa.gcc_phat(X[i][a:b], X[ref][a:b], base)
            lags.append(ll[int(np.argmax(rr))])
        out[nm] = float(np.std(lags) * 1e6)
    return out

def apply(S, jit, thresh_us=25.0, inflate=False):
    """S: çözücü alıcı listesi; jit: {ad: µs}. Varsayılan: yalnız bilgi/bayrak ('ölçüm kararsızlığı').
    inflate=True σ büyütür — kıyasta zararlı çıktı (parça başına farklı yola kilitlenme), kapalı."""
    vals = []
    for c in S:
        j = jit.get(c['name'])
        if j is None: continue
        vals.append(j); c['jitter_us'] = j
        if inflate: c['sig_extra_us'] = float(np.hypot(c.get('sig_extra_us', 0.0), j))
    disturbed = bool(vals and np.median(vals) > thresh_us)
    return dict(median_jitter_us=float(np.median(vals)) if vals else None, unstable=disturbed)
