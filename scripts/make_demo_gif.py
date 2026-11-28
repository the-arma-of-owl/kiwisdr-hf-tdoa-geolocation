"""Tanıtım GIF'i: ekran görüntülerinden macOS ekran kaydı tarzı (pencere çerçevesi, trafik ışıkları, gölge, geçişler)."""
import sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont
D = '/tmp/claude-chrome-screenshots-gtuhsw/'
SCENES = [
    ('screenshot-1795880690980-4.jpg', 'Coverage — expected error with the best 6 public KiwiSDRs, anywhere on Earth'),
    ('screenshot-1795880694639-5.jpg', 'Coverage — expected error with the best 6 public KiwiSDRs, anywhere on Earth'),
    ('screenshot-1795880709649-6.jpg', 'Live ionosphere — IRI model + 24 ionosondes, at true height'),
    ('screenshot-1795880725233-7.jpg', 'On air now — known transmitters (EiBi + KiwiSDR refs): listen or measure'),
    ('screenshot-1795880773000-12.jpg', 'RWM 9996 kHz — located within 3 km; multi-hop skywave paths, 95% region'),
    ('screenshot-1795880784157-13.jpg', 'Honest uncertainty — rival solution detected, result flagged "ambiguous"'),
    ('screenshot-1795881257137-16.jpg', 'Listen · record · decode — CW, RTTY, APRS, EAS, DTMF'),
]
W, H = 960, 620            # tuval
WIN_W = 860                # pencere genişliği
def font(sz, bold=False):
    for p in ('/usr/share/fonts/inter/InterVariable.ttf', '/usr/share/fonts/TTF/Inter-Regular.ttf', '/usr/share/fonts/noto/NotoSans-Regular.ttf',
              '/usr/share/fonts/TTF/DejaVuSans.ttf'):
        try: return ImageFont.truetype(p, sz)
        except OSError: pass
    return ImageFont.load_default()
F_TITLE, F_CAP = font(12), font(15)

def wallpaper():
    bg = Image.new('RGB', (W, H))
    top, bot = (232, 228, 221), (196, 205, 222)       # sıcak taş → soluk lacivert (macOS benzeri yumuşak)
    for y in range(H):
        t = y / H; c = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        ImageDraw.Draw(bg).line([(0, y), (W, y)], fill=c)
    blob = Image.new('L', (W, H), 0); ImageDraw.Draw(blob).ellipse([W * .55, -H * .2, W * 1.2, H * .6], fill=90)
    blob = blob.filter(ImageFilter.GaussianBlur(120))
    tint = Image.new('RGB', (W, H), (10, 42, 102))
    return Image.composite(tint, bg, blob)

def window(shot):
    shot = shot.convert('RGB')
    sw = WIN_W; sh = int(shot.height * sw / shot.width); shot = shot.resize((sw, sh), Image.LANCZOS)
    bar = 30; ww, wh = sw, sh + bar
    win = Image.new('RGBA', (ww, wh), (0, 0, 0, 0))
    d = ImageDraw.Draw(win)
    d.rounded_rectangle([0, 0, ww - 1, wh - 1], radius=12, fill=(246, 245, 243, 255), outline=(205, 205, 210, 255))
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        d.ellipse([14 + i * 20, 9, 26 + i * 20, 21], fill=c)
    t = 'GRGN — localhost:8765'; tw = d.textlength(t, font=F_TITLE); d.text(((ww - tw) / 2, 8), t, fill=(90, 92, 98), font=F_TITLE)
    mask = Image.new('L', (sw, sh), 0); ImageDraw.Draw(mask).rounded_rectangle([0, -12, sw - 1, sh - 1], radius=12, fill=255)
    win.paste(shot, (0, bar), mask)
    return win

BG = wallpaper()
def frame(shot, cap):
    img = BG.copy().convert('RGBA'); win = window(shot)
    x = (W - win.width) // 2; y = 26
    sh = Image.new('RGBA', (win.width + 80, win.height + 80), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([40, 52, 40 + win.width, 52 + win.height], radius=14, fill=(0, 12, 31, 95))
    sh = sh.filter(ImageFilter.GaussianBlur(22)); img.alpha_composite(sh, (x - 40, y - 40))
    img.alpha_composite(win, (x, y))
    d = ImageDraw.Draw(img); tw = d.textlength(cap, font=F_CAP); cx = (W - tw) / 2; cy = y + win.height + 18
    d.rounded_rectangle([cx - 18, cy - 8, cx + tw + 18, cy + 28], radius=18, fill=(255, 255, 255, 215))
    d.text((cx, cy - 1), cap, fill=(0, 12, 31), font=F_CAP)
    return img.convert('RGB')

frames, durs = [], []
F = [frame(Image.open(D + f), c) for f, c in SCENES]
for i, fr in enumerate(F):
    frames.append(fr); durs.append(1900 if i not in (0,) else 1300)
    nxt = F[(i + 1) % len(F)]
    for k in range(1, 4):                                    # çapraz geçiş
        frames.append(Image.blend(fr, nxt, k / 4)); durs.append(80)
# ortak palet: sahnelerden örnek + pencere düğmesi renkleri (küçük renkli alanlar kaybolmasın)
mont = Image.new('RGB', (W, H * 2 + 40))
mont.paste(F[0], (0, 0)); mont.paste(F[len(F) // 2], (0, H))
sw = ImageDraw.Draw(mont)
for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64), (10, 42, 102), (181, 138, 60), (165, 81, 63)]):
    sw.rectangle([i * 60, H * 2, i * 60 + 59, H * 2 + 39], fill=c)
ref = mont.quantize(colors=160, method=Image.Quantize.MEDIANCUT)
pal = [f.quantize(palette=ref, dither=Image.Dither.FLOYDSTEINBERG) for f in frames]
out = sys.argv[1] if len(sys.argv) > 1 else 'docs/demo.gif'
pal[0].save(out, save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True, disposal=1)
print(out, len(frames), 'kare')
