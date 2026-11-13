"""Derive the textures the Busan drive slice needs from the repository photo facades and fonts.

Writes PNGs to Assets/BusanEnvironment/GeneratedSlice/tex. Facade crops are floor-aligned
so they tile vertically; signs use the Nanum Gothic font already in the project (OFL).
Sign texts are generic Busan-flavoured trade names, never real shop names or brands.
Run: py -3 tools/make-busan-slice-textures.py
"""
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'unity/InputProbe/Assets'
SRC = ASSETS / 'ParkingLotEnvironment/KoreanAssets'
FONT = ASSETS / 'ParkingLotEnvironment/Fonts/ParkingSigns.ttf'
OUT = ASSETS / 'BusanEnvironment/GeneratedSlice/tex'

SIGNS = ['돼지국밥', '밀면', '회센터', '씨앗호떡', '노래연습장', '부동산', '약국', '치킨',
         '편의점', '해물탕', '광안리횟집', '분식', '카페', '미용실', '세탁소', '한의원',
         '호프', '곱창', '칼국수', '족발', '포차', '수제버거', '안경', '꽃집',
         '이발소', '막걸리', '당구장', 'PC방', '학원', '정육점', '국수', '생선구이']
PALETTE = [((200, 40, 40), (255, 255, 255)), ((30, 70, 150), (255, 255, 255)), ((250, 215, 60), (30, 30, 30)),
           ((245, 245, 240), (30, 60, 140)), ((35, 35, 40), (255, 220, 80)), ((30, 120, 80), (255, 255, 255)),
           ((235, 120, 40), (255, 255, 255)), ((70, 160, 170), (255, 255, 255))]


def crop(name, box_fn, out):
    im = Image.open(SRC / name).convert('RGB')
    w, h = im.size
    im.crop(box_fn(w, h)).save(OUT / out)


def glass():
    rnd = random.Random(7)
    size = 512
    im = Image.new('RGB', (size, size))
    d = ImageDraw.Draw(im)
    pane = size // 2
    for gy in range(2):
        for gx in range(2):
            base = rnd.choice([(52, 78, 98), (44, 70, 92), (60, 88, 108), (48, 72, 86)])
            x0, y0 = gx * pane, gy * pane
            for y in range(pane):
                t = y / pane
                c = tuple(int(v * (1.25 - 0.55 * t)) for v in base)
                d.line([(x0, y0 + y), (x0 + pane, y0 + y)], fill=c)
            spandrel = int(pane * 0.26)
            d.rectangle([x0, y0 + pane - spandrel, x0 + pane, y0 + pane], fill=tuple(int(v * 0.62) for v in base))
            d.rectangle([x0, y0, x0 + pane - 1, y0 + pane - 1], outline=(168, 176, 184), width=5)
    im.save(OUT / 'glass.png')


def signs():
    font = ImageFont.truetype(str(FONT), 78)
    cw, ch, cols, rows = 512, 128, 4, 8
    sheet = Image.new('RGB', (cw * cols, ch * rows))
    d = ImageDraw.Draw(sheet)
    for i, text in enumerate(SIGNS[:cols * rows]):
        x, y = (i % cols) * cw, (i // cols) * ch
        bg, fg = PALETTE[i % len(PALETTE)]
        d.rectangle([x, y, x + cw, y + ch], fill=bg)
        d.rectangle([x + 4, y + 4, x + cw - 5, y + ch - 5], outline=fg, width=3)
        box = d.textbbox((0, 0), text, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        scale = min(1.0, (cw - 40) / tw)
        f = font if scale >= 1 else ImageFont.truetype(str(FONT), int(78 * scale))
        box = d.textbbox((0, 0), text, font=f)
        d.text((x + (cw - (box[2] - box[0])) / 2 - box[0], y + (ch - (box[3] - box[1])) / 2 - box[1]), text, font=f, fill=fg)
    sheet.save(OUT / 'signs.png')


VSIGNS = ['돼지국밥', '밀면 맛집', '노래방', '부동산', '약국', '치킨', '편의점', '호프',
          '한의원', '미용실', '횟집', '분식', '카페', '당구장', '안경', '학원']


def vsigns():
    font = ImageFont.truetype(str(FONT), 70)
    cw, ch, cols, rows = 128, 512, 8, 2
    sheet = Image.new('RGB', (cw * cols, ch * rows))
    d = ImageDraw.Draw(sheet)
    for i, text in enumerate(VSIGNS):
        x, y = (i % cols) * cw, (i // cols) * ch
        bg, fg = PALETTE[(i + 3) % len(PALETTE)]
        d.rectangle([x, y, x + cw, y + ch], fill=bg)
        d.rectangle([x + 4, y + 4, x + cw - 5, y + ch - 5], outline=fg, width=3)
        chars = [c for c in text if c != ' ']
        step = min(86, (ch - 40) // max(1, len(chars)))
        top = y + (ch - step * len(chars)) // 2
        for k, c in enumerate(chars):
            box = d.textbbox((0, 0), c, font=font)
            d.text((x + (cw - (box[2] - box[0])) / 2 - box[0], top + k * step + (step - (box[3] - box[1])) / 2 - box[1]), c, font=font, fill=fg)
    sheet.save(OUT / 'signs_v.png')


def truss():
    w, h = 512, 256
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    col = (255, 255, 255, 255)
    d.rectangle([0, 0, w, 26], fill=col)
    d.rectangle([0, h - 26, w, h], fill=col)
    d.rectangle([0, 0, 16, h], fill=col)
    d.rectangle([w - 16, 0, w, h], fill=col)
    d.line([(8, 26), (w - 8, h - 26)], fill=col, width=15)
    d.line([(w - 8, 26), (8, h - 26)], fill=col, width=15)
    im.save(OUT / 'truss_x.png')


def tile_noise(size, rnd, wavelength_px, octaves=1):
    """Seamless band-limited noise in [-1, 1] (filtered white noise in the Fourier domain, so it wraps)."""
    n = np.zeros((size, size))
    for o in range(octaves):
        w = wavelength_px / (2 ** o)
        spec = np.fft.fft2(rnd.standard_normal((size, size)))
        fy = np.fft.fftfreq(size)[:, None]
        fx = np.fft.fftfreq(size)[None, :]
        f = np.hypot(fx, fy) + 1e-9
        spec *= np.exp(-((f * w) ** 2) / 2.0) * (f * w > 0.15)   # band pass around 1/w
        layer = np.real(np.fft.ifft2(spec))
        layer /= layer.std() + 1e-9
        n += layer / (1.6 ** o)
    return n / (np.abs(n).max() + 1e-9)


def road_macro():
    """Asphalt macro variation, 96 m seamless on 1024 px (9.4 cm/px). R: brightness (128 = neutral),
    G: smoothness (128 = neutral, oil stains glossier), B: crack mask. Used by SliceRoad.shader."""
    size = 1024
    rnd = np.random.default_rng(20261109)
    big = tile_noise(size, rnd, 220)       # ~20 m blotches
    mid = tile_noise(size, rnd, 60)        # ~6 m
    fine = tile_noise(size, rnd, 9)
    bright = 0.5 + 0.10 * big + 0.05 * mid + 0.025 * fine
    smooth = 0.5 + 0.06 * big
    crack = np.zeros((size, size))
    canvas = Image.new('L', (size * 3, size * 3), 0)
    d = ImageDraw.Draw(canvas)
    pyr = random.Random(11)
    # repair patches: darker (fresh) or lighter rectangles, random heading
    patches = Image.new('L', (size * 3, size * 3), 128)
    pd = ImageDraw.Draw(patches)
    for _ in range(26):
        cx, cy = pyr.uniform(0, size), pyr.uniform(0, size)
        w, h = pyr.uniform(18, 52), pyr.uniform(10, 30)   # 1.7-4.9 m x 0.9-2.8 m
        a = pyr.uniform(0, 3.14159)
        val = pyr.choice([92, 100, 108, 158, 148])
        pts = []
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = sx * w / 2, sy * h / 2
            pts.append((x * np.cos(a) - y * np.sin(a), x * np.sin(a) + y * np.cos(a)))
        for ox in range(3):
            for oy in range(3):
                pd.polygon([(size * ox + cx + px, size * oy + cy + py) for px, py in pts], fill=val)
    patch = np.asarray(patches, dtype=float)[size:2 * size, size:2 * size] / 128.0 - 1.0
    from scipy.ndimage import gaussian_filter
    patch = gaussian_filter(patch, 0.8)
    bright += 0.16 * patch
    # long cracks: random walks, 1 px wide
    for _ in range(22):
        x, y = pyr.uniform(0, size), pyr.uniform(0, size)
        a = pyr.uniform(0, 6.283)
        for _ in range(pyr.randint(60, 200)):
            a += pyr.uniform(-0.16, 0.16)
            nx, ny = x + np.cos(a) * 2.2, y + np.sin(a) * 2.2
            for ox in range(3):
                for oy in range(3):
                    d.line([(size * ox + x, size * oy + y), (size * ox + nx, size * oy + ny)], fill=255, width=1)
            x, y = nx % size, ny % size
    crack = np.asarray(canvas, dtype=float)[size:2 * size, size:2 * size] / 255.0
    crack = np.clip(gaussian_filter(crack, 0.7) * 2.2, 0, 1)
    bright -= 0.05 * crack   # one pixel here is 9 cm: a stronger line reads as a thick black stripe across the lanes
    # oil stains: soft dark blobs, glossier
    oil = np.zeros((size, size))
    yy, xx = np.mgrid[0:size, 0:size]
    for _ in range(70):
        cx, cy, r = pyr.uniform(0, size), pyr.uniform(0, size), pyr.uniform(2.5, 7.5)
        dx = np.minimum(np.abs(xx - cx), size - np.abs(xx - cx))
        dy = np.minimum(np.abs(yy - cy), size - np.abs(yy - cy))
        oil = np.maximum(oil, np.exp(-((dx ** 2 + dy ** 2) / (r * r)) * 1.3) * pyr.uniform(0.5, 1.0))
    bright -= 0.16 * oil
    smooth += 0.22 * oil
    img = np.stack([np.clip(bright, 0, 1), np.clip(smooth, 0, 1), crack], axis=-1)
    Image.fromarray((img * 255).astype(np.uint8), 'RGB').save(OUT / 'road_macro.png')


def sidewalk_paving():
    """Interlocking concrete pavers, 1.6 m seamless tile on 512 px. Albedo with per-block brightness, joints; matching normal map."""
    from scipy.ndimage import gaussian_filter
    size = 512
    rnd = np.random.default_rng(77)
    bw, bh = 32, 16                       # 10 x 5 cm blocks at 3.1 mm/px: 16 x 32 blocks per tile
    height = np.zeros((size, size))
    tone = np.zeros((size, size))
    for row in range(size // bh):
        shift = (row % 2) * (bw // 2)
        for col in range(size // bw):
            v = rnd.normal(0, 0.07)
            x0, y0 = (col * bw + shift) % size, row * bh
            xs = (np.arange(bw) + x0) % size
            for yy in range(bh):
                tone[y0 + yy, xs] = v
                # joint 1.5 px, bevel 1 px
                height[y0 + yy, xs] = 1.0
            height[y0, xs] = 0.0
            height[y0 + bh - 1, xs] = 0.3
            height[y0:y0 + bh, xs[0]] = 0.0
            height[y0:y0 + bh, xs[-1]] = 0.3
    height = gaussian_filter(height, 0.7, mode='wrap')
    grain = tile_noise(size, rnd, 3) * 0.04 + tile_noise(size, rnd, 40) * 0.05
    base = np.array([0.66, 0.65, 0.62])
    lum = 1.0 + tone + grain - (1.0 - np.clip(height, 0, 1)) * 0.28
    img = np.clip(base[None, None, :] * lum[..., None], 0, 1)
    Image.fromarray((img * 255).astype(np.uint8), 'RGB').save(OUT / 'sidewalk_paving.png')
    gy, gx = np.gradient(height)
    strength = 3.5
    n = np.stack([-gx * strength, -gy * strength, np.ones_like(height)], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    Image.fromarray(((n * 0.5 + 0.5) * 255).astype(np.uint8), 'RGB').save(OUT / 'sidewalk_paving_nor.png')


def tactile():
    """Yellow tactile guide block: bars along the strip (u), 128 px for ~0.3 m."""
    size = 128
    img = np.zeros((size, size, 3))
    base = np.array([0.80, 0.62, 0.10])
    for y in range(size):
        k = (y % 32) / 32.0
        bar = 1.0 if 0.18 < k < 0.82 else 0.0
        img[y, :, :] = base * (0.78 + 0.28 * bar)
    img *= (0.92 + 0.08 * np.random.default_rng(3).random((size, size, 1)))
    Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), 'RGB').save(OUT / 'tactile.png')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # apartment: 887x1774 = 6 bays x 20 floors (88.7 px per floor)
    crop('apartment_facade.png', lambda w, h: (0, h - round(h * 2 / 20), w, h), 'apt_ground.png')
    crop('apartment_facade.png', lambda w, h: (0, round(h * 6 / 20), w, round(h * 10 / 20)), 'apt_mid.png')
    # villa: 4 floors, door in the bottom row; floors 2-3 tile vertically for shop upper storeys
    crop('villa_facade_ivory_v29.png', lambda w, h: (0, h // 4, w, h * 3 // 4), 'villa_mid.png')
    glass()
    signs()
    vsigns()
    truss()
    road_macro()
    sidewalk_paving()
    tactile()
    print('textures ->', OUT)


if __name__ == '__main__':
    main()
