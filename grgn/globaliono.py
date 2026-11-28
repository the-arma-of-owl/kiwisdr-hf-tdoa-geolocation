"""Küresel iyonosfer: IRI (PyIRI) arka plan + canlı iyonosonda düzeltmesi (basit veri asimilasyonu).
foF2: oransal düzeltme, hmF2: farksal düzeltme; düzeltmeler Gauss çekirdeğiyle (L≈1500 km) yayılır,
iyonosondadan uzakta model değerine döner."""
import datetime, numpy as np
import PyIRI, PyIRI.main_library as ml
from . import iono

def _gc(la1, lo1, la2, lo2):
    p1, p2 = np.radians(la1), np.radians(la2); dl = np.radians(lo2 - lo1)
    a = np.sin((p2 - p1) / 2)**2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2)**2
    return 2 * 6371 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))

def iri_grid(when, step=2.5, f107=None):
    lat = np.arange(-87.5, 87.6, step); lon = np.arange(-180, 180, step)
    LA, LO = np.meshgrid(lat, lon, indexing='ij')
    ut = when.hour + when.minute / 60
    if f107 is None:
        sw = iono.space_weather(); f107 = float(sw['f107']['flux']) if sw.get('f107') else 120.0
    F2, F1, E, Es, sun, mag, EDP = ml.IRI_density_1day(when.year, when.month, when.day, np.array([ut]),
                                                      LO.ravel(), LA.ravel(), np.array([300.0]), f107, PyIRI.coeff_dir, 0)
    g = lambda a: np.asarray(a)[0].reshape(LA.shape)
    return dict(lat=lat, lon=lon, LA=LA, LO=LO, fof2=g(F2['fo']), hmf2=g(F2['hm']), m3000=g(F2['M3000']),
                foe=g(E['fo']), hme=g(E['hm']), bbot=g(F2['B_bot']), f107=f107, ut=ut)

def assimilate(G, sondes, L=1500.0):
    """İyonosonda gözlemleriyle IRI ızgarasını düzelt. Dönüş: yeni alanlar + güven (0..1)."""
    LA, LO = G['LA'], G['LO']
    num_f = np.zeros_like(LA); num_h = np.zeros_like(LA); den = np.zeros_like(LA); den_h = np.zeros_like(LA)
    used = []
    for s in sondes:
        if s.get('fof2') is None: continue
        # modelin iyonosonda noktasındaki değeri (en yakın ızgara)
        i = np.argmin(abs(G['lat'] - s['lat'])); j = np.argmin(abs(G['lon'] - ((s['lon'] + 180) % 360 - 180)))
        fm, hm = G['fof2'][i, j], G['hmf2'][i, j]
        if not (fm > 0): continue
        w = np.exp(-(_gc(LA, LO, s['lat'], s['lon']) / L)**2)
        num_f += w * np.log(s['fof2'] / fm); den += w
        if s.get('hmf2'):
            num_h += w * (s['hmf2'] - hm); den_h += w
        used.append(dict(name=s['name'], obs=s['fof2'], model=round(float(fm), 2), hobs=s.get('hmf2'), hmodel=round(float(hm), 1)))
    conf = 1 - np.exp(-den * 3)                 # kaç gözleme yakın
    fof2 = G['fof2'] * np.exp(num_f / (den + 0.3))   # 0.3: ön bilgi ağırlığı (uzakta modele dön)
    hmf2 = G['hmf2'] + num_h / (den_h + 0.3)
    return dict(fof2=fof2, hmf2=hmf2, muf3000=fof2 * G['m3000'], conf=conf, used=used)

def effective_f107(when, sondes, grid=(70, 90, 110, 130, 150, 175, 200, 230)):
    """Dünyadaki iyonosondalara en iyi uyan etkin F10.7 (foF2 log-oranı medyanı ≈ 0)."""
    best = None
    for f in grid:
        G = iri_grid(when, 5.0, f)
        r = []
        for s in sondes:
            if s.get('fof2') is None: continue
            i = np.argmin(abs(G['lat'] - s['lat'])); j = np.argmin(abs(G['lon'] - ((s['lon'] + 180) % 360 - 180)))
            if G['fof2'][i, j] > 0: r.append(np.log(s['fof2'] / G['fof2'][i, j]))
        if not r: return None
        m = float(np.median(r))
        if best is None or abs(m) < abs(best[1]): best = (f, m)
    return best[0]

def snapshot(when=None, step=2.5):
    when = when or datetime.datetime.utcnow()
    sd = iono.sondes(at=when, max_age_h=1.5)
    f_eff = effective_f107(when, sd)
    G = iri_grid(when, step, f_eff)
    A = assimilate(G, sd)
    A['f107_eff'] = f_eff
    return G, A
