"""İyonosonda ölçümlerinden dikey elektron yoğunluğu profili (Chapman E + F2 katmanları) ve
eğik yol için sanal yükseklik (secant yasası + Breit–Tuve grup yolu + Martyn eşdeğer yol teoremi).

Profil:   fp²(h) = foE²·ch((h-hmE)/HE) + foF2²·ch((h-hmF2)/HF)   ch(z)=exp(1-z-e^{-z})
Sanal yükseklik (dikey eşdeğer frekans fv): h'(fv) = ∫₀^{hr} dh / sqrt(1 - fp²(h)/fv²)
Eğik yol (frekans f, yer menzili d): yansıma noktasında geliş açısı i, fv = f·cos(i)·k (k: küresellik düzeltmesi),
h' ile ayna geometrisi → i güncellenir (sabit nokta yinelemesi).
"""
import numpy as np
R = 6371.0

def chap(z):
    return np.exp(1 - z - np.exp(-z))

class Profile:
    def __init__(self, foE=3.2, hmE=110.0, HE=8.0, foF2=8.5, hmF2=250.0, HF=45.0, foF1=None):
        self.foE, self.hmE, self.HE, self.foF2, self.hmF2, self.HF = foE, hmE, HE, foF2, hmF2, HF
        self.h = np.arange(60.0, 800.0, 0.25)
        fp2 = foE**2 * chap((self.h - hmE) / HE) + foF2**2 * chap((self.h - hmF2) / HF)
        self.fp = np.sqrt(np.maximum(fp2, 0))

    def virtual_height(self, fv):
        """fv [MHz] için (h', hr). fp² parça-doğrusal kabulüyle tam integral:
        segment içinde u = 1 - fp²/fv² doğrusal → ∫dh/√u = 2(√u0 - √u1)·Δh/(u0 - u1)."""
        fp2 = self.fp**2; v2 = fv * fv
        above = np.where(fp2 >= v2)[0]
        if not len(above): return None, None
        k = above[0]
        if k == 0: return float(self.h[0]), float(self.h[0])
        u = 1 - fp2[:k + 1] / v2
        h = self.h[:k + 1]
        # yansıma noktası: u=0 doğrusal enterpolasyonla
        hr = h[k - 1] + u[k - 1] / (u[k - 1] - u[k]) * (h[k] - h[k - 1])
        hh = np.r_[h[:k], hr]; uu = np.r_[u[:k], 0.0]
        du = uu[:-1] - uu[1:]; dh = np.diff(hh)
        flat = np.abs(du) < 1e-9
        seg = np.where(flat, dh / np.sqrt(np.maximum(uu[:-1], 1e-12)),
                       2 * (np.sqrt(np.maximum(uu[:-1], 0)) - np.sqrt(np.maximum(uu[1:], 0))) * dh / np.where(flat, 1, du))
        return float(hh[0] + seg.sum()), float(hr)

def oblique(prof, f, d_hop, iters=8, kcorr=1.0):
    """f [MHz], tek sekme yer menzili d_hop [km] → (h', hr, yükselim°) ya da None (yansımaz)."""
    th = d_hop / R
    hv = prof.hmF2 * 0.9
    for _ in range(iters):
        # ayna h' geometrisi: yükselim β, katmandaki geliş açısı i
        beta = np.arctan2(np.cos(th / 2) - R / (R + hv), np.sin(th / 2))
        sin_i = R * np.cos(beta) / (R + hv)
        cos_i = np.sqrt(max(1 - sin_i**2, 1e-9))
        fv = f * cos_i * kcorr
        h_new, hr = prof.virtual_height(fv)
        if h_new is None: return None
        if abs(h_new - hv) < 0.2: hv = h_new; break
        hv = 0.5 * hv + 0.5 * h_new
    beta = np.degrees(np.arctan2(np.cos(th / 2) - R / (R + hv), np.sin(th / 2)))
    return hv, hr, beta

def group_path(prof_fn, f, lat_t, lon_t, lat_r, lon_r, n, gc_km, mid_fn):
    """n sekmeli yolun grup uzunluğu [km]; her sekme kendi orta noktasındaki profili kullanır."""
    D = gc_km(lat_t, lon_t, lat_r, lon_r); d = D / n; total = 0.0; betas = []
    for k in range(n):
        la, lo = mid_fn(lat_t, lon_t, lat_r, lon_r, (k + 0.5) / n)
        o = oblique(prof_fn(la, lo), f, d)
        if o is None: return None, None
        hv, hr, beta = o
        th = d / R
        total += 2 * np.sqrt(R**2 + (R + hv)**2 - 2 * R * (R + hv) * np.cos(th / 2))
        betas.append(beta)
    return total, min(betas)

def ray_table(prof, f, betas=np.arange(0.5, 75.0, 0.1)):
    """Yükselim açısı taraması: her β için ilk yansıyan katman, sanal yükseklik, tek sekme menzili ve grup yolu.
    Dönüş: monoton dallar listesi [dict(D, P, beta, layer)]  (D artan sırada)."""
    rows = []
    for b in betas:
        br = np.radians(b); hv = 100.0; ok = True
        for _ in range(30):
            sin_i = R * np.cos(br) / (R + hv); cos_i = np.sqrt(max(1 - sin_i**2, 1e-9))
            hn, hr = prof.virtual_height(f * cos_i)
            if hn is None: ok = False; break
            if abs(hn - hv) < 0.05: hv = hn; break
            hv = hn
        if not ok: rows.append(None); continue
        gam = np.pi / 2 - br - np.arcsin(R * np.cos(br) / (R + hv))   # merkez yarı açısı
        D = 2 * R * gam
        P = 2 * np.sqrt(R**2 + (R + hv)**2 - 2 * R * (R + hv) * np.cos(gam))
        layer = 'E' if hr < 150 else 'F'
        rows.append((D, P, b, layer, hv))
    # dallar: her katman için kesintisiz segment, atlama mesafesinde (min D) alçak/yüksek ışın olarak ikiye böl
    branches = []
    segs, cur = [], []
    for r in rows:
        if r is None or (cur and r[3] != cur[-1][3]):
            if len(cur) >= 3: segs.append(cur)
            cur = [] if r is None else [r]
        else:
            cur.append(r)
    if len(cur) >= 3: segs.append(cur)
    for sg in segs:
        D = np.array([c[0] for c in sg]); km = int(np.argmin(D)) if sg[0][3] == 'F' else len(sg) - 1
        # E katmanında genelde D β ile azalır; yine de min'den böl
        km = int(np.argmin(D))
        for part, tag in ((sg[:km + 1], 'alçak'), (sg[km:], 'yüksek')):
            if len(part) < 3: continue
            Dp = np.array([c[0] for c in part]); o = np.argsort(Dp)
            # monotonluk zorla (küçük sayısal titreşimi temizle)
            Ds = np.maximum.accumulate(Dp[o])
            branches.append(dict(D=Ds, P=np.array([c[1] for c in part])[o], beta=np.array([c[2] for c in part])[o],
                                 layer=part[0][3], ray=tag, hv=np.array([c[4] for c in part])[o]))
    return branches

def mode_paths(branches, D, nmax=3, min_beta=1.0):
    """Toplam menzil D (dizi) için tüm (dal, sekme) yollarının grup uzunluğu: dict(key -> P dizisi, nan=yok)."""
    D = np.asarray(D, float); out = {}
    for bi, b in enumerate(branches):
        lab = f"{b['layer']}{'' if b['ray'] == 'alçak' else 'p'}"
        for n in range(1, nmax + 1):
            d = D / n
            inr = (d >= b['D'][0]) & (d <= b['D'][-1])
            bet = np.interp(d, b['D'], b['beta'])
            P = np.where(inr & (bet >= min_beta), n * np.interp(d, b['D'], b['P']), np.nan)
            out[(bi, n, f"{n}{lab}")] = P
    return out

class ArrayProfile(Profile):
    """Herhangi bir fp(h) dizisinden profil (ör. PyIRI elektron yoğunluğu)."""
    def __init__(self, h_km, fp_mhz, hmF2=None):
        self.h = np.asarray(h_km, float); self.fp = np.asarray(fp_mhz, float)
        self.hmF2 = hmF2 if hmF2 else float(self.h[np.argmax(self.fp)])

def iri_profile(lat, lon, when, f107, sondes=None, L=1500.0):
    """PyIRI profili (60–800 km), yerel iyonosonda düzeltmesiyle: F2 kısmı foF2 oranı kadar ölçeklenir, hmF2 kaydırılır."""
    import PyIRI, PyIRI.main_library as ml
    alt = np.arange(60.0, 800.0, 1.0)
    ut = when.hour + when.minute / 60
    F2, F1, E, Es, sun, mag, EDP = ml.IRI_density_1day(when.year, when.month, when.day, np.array([ut]), np.array([lon]), np.array([lat]),
                                                      alt, f107, PyIRI.coeff_dir, 0)
    ne = np.asarray(EDP)[0, :, 0]
    fp = 8.98e-6 * np.sqrt(np.maximum(ne, 0))
    fo, hm = float(np.asarray(F2['fo'])[0, 0]), float(np.asarray(F2['hm'])[0, 0])
    if sondes:
        from . import globaliono
        w = np.array([np.exp(-(globaliono._gc(lat, lon, s['lat'], s['lon']) / L)**2) for s in sondes if s.get('fof2')])
        rf = np.array([s['fof2'] for s in sondes if s.get('fof2')])
        hh = [(s['hmf2'], np.exp(-(globaliono._gc(lat, lon, s['lat'], s['lon']) / L)**2)) for s in sondes if s.get('hmf2')]
        if w.sum() > 0.05:
            # ölçeklenecek oran: iyonosonda ile IRI'nin o noktadaki farkını yaklaşık olarak sondaların ağırlıklı foF2'si / IRI foF2
            ratio = np.exp(np.sum(w * np.log(rf / fo)) / (w.sum() + 0.3))
            dh = (sum(wi * (h - hm) for h, wi in hh) / (sum(wi for _, wi in hh) + 0.3)) if hh else 0.0
            # F2 bölgesini (hmF2'nin 60 km altından yukarısı) ölçekle ve kaydır
            mask = alt >= hm - 60
            fp2 = fp.copy(); fp2[mask] *= ratio
            fp = np.interp(alt, alt + np.where(mask, dh, 0), fp2)
            hm += dh; fo *= ratio
    return ArrayProfile(alt, fp, hm), dict(foF2=fo, hmF2=hm)
