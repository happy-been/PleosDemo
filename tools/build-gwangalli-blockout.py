"""500 m of 광안해변로 (Gwangalli beach road) as its own scene: geometry, materials and camera views for BusanGwangalliBlockout.cs.

Aim (the user's words, 2026-11-11): keep only the overall structure of the real place, give up real proportions and sizes, and
make what the driver sees up close feel real. So the near field is built in detail (asphalt, gutter, kerb stones, paving, shop
fronts with glass, frames, doors and signs, promenade furniture, queued cars) and the far field is a silhouette (skyline boxes,
the bridge, hills). No people (decided), and no trees until they can be made realistic. One thing is made larger than life on
purpose: the beach's lettering sculpture ("안녕, 광안리"), so the place is recognised at a glance from the driver's seat.

Structure from the OpenStreetMap extracts in docs/concepts (ODbL): road line, beach outline, building footprints and storeys,
side streets. What stands there from two roadview observations (2026-03); nothing is copied from them, signs carry generic words.
Estimates: road height 4 m, lane width, bridge deck and tower heights, storeys of untagged buildings, every furniture spacing.

Coordinates are the drive map's world coordinates (x east, z north, metres); heights are metres above the sea plane.
Run with the venv that has shapely, mapbox_earcut and PIL."""
import json
import math
import random
from pathlib import Path

import mapbox_earcut
import numpy as np
import shapely
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath
from PIL import Image, ImageDraw, ImageFont
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import substring, unary_union

ROOT = Path(__file__).resolve().parents[1]
CONCEPTS = ROOT / 'docs/concepts'
DATA = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data'
OUT = DATA / 'GwangalliBlockout.json'
TEX_DIR = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Blockout/tex'
TEX = 'Assets/BusanEnvironment/Blockout/tex/'

ROAD_WAY = 165503746
STRETCH = ((5081.0, 3338.0), (5354.0, 3736.0))
MARGIN = 90.0
ROAD_Y = 4.0
KERB = 0.16
BASE = ROAD_Y + KERB          # paving level
HALF = 3.5
FLOOR = 3.3
SAND_TOP = BASE - 0.45
DECK_Y, DECK_DEPTH, DECK_W, TOWER_Y = 40.0, 9.0, 24.0, 105.0

PH = 'Assets/BusanEnvironment/GeneratedSlice/tex/ph/'
LOOK = 'Assets/_Parkside/Lookdev/Textures/'
KOR = 'Assets/ParkingLotEnvironment/KoreanAssets/'
ASPH, ASPH_N = LOOK + 'asphalt_03/asphalt_03_diff_2k.jpg', LOOK + 'asphalt_03/asphalt_03_nor_gl_2k.jpg'
PAVE, PAVE_N = PH + 'concrete_pavers_diff_2k.jpg', PH + 'concrete_pavers_nor_gl_2k.jpg'
CONC, CONC_N = PH + 'rough_concrete_diff_2k.jpg', PH + 'rough_concrete_nor_gl_2k.jpg'
SLAB, SLAB_N = LOOK + 'concrete_floor/concrete_floor_diff_2k.jpg', LOOK + 'concrete_floor/concrete_floor_nor_gl_2k.jpg'
GRASS, GRASS_N = KOR + 'grass_ground_diff_2k.jpg', KOR + 'grass_ground_nor_gl_2k.jpg'
WOOD, WOOD_N = LOOK + 'brown_planks_03/brown_planks_03_diff_1k.jpg', LOOK + 'brown_planks_03/brown_planks_03_nor_gl_1k.jpg'
SEA_N = 'Assets/BusanEnvironment/GeneratedSlice/tex/sea_normal.png'


def ground(tex='', nor='', tint=(1, 1, 1), tile=2.0, smooth=0.1, bump=1.0, vary=0.3, stain=0.2, along=True, shadows=False):
    return dict(kind='ground', tex=tex, nor=nor, tint=list(tint), tile=tile, smooth=smooth, metal=0.0, bump=bump, vary=vary, stain=stain,
                along=along, shadows=shadows, flipg=False, alpha=False, grime=0.0)


def surface(tex='', nor='', tint=(1, 1, 1), smooth=0.1, metal=0.0, bump=1.0, alpha=False, shadows=True, grime=0.0, emit=0.0):
    """grime: rain streaks and blotches from the shader, in world space (clean flat colour was what made the walls look fake)."""
    return dict(kind='surface', tex=tex, nor=nor, tint=list(tint), tile=1.0, smooth=smooth, metal=metal, bump=bump, vary=0.0, stain=0.0,
                along=False, shadows=shadows, flipg=True, alpha=alpha, grime=grime, emit=emit)


MAT = {
    # the ground: world-mapped, laid along the road direction
    'asphalt': ground(ASPH, ASPH_N, (0.62, 0.62, 0.64), 4.0, 0.16, 1.0, 0.45, 0.35),
    'asphalt_alley': ground(ASPH, ASPH_N, (0.72, 0.71, 0.70), 3.2, 0.12, 1.0, 0.55, 0.5),
    'gutter': ground('', SLAB_N, (0.47, 0.47, 0.45), 3.0, 0.12, 0.7, 0.45, 0.8),      # the concrete gutter: grey (tinted asphalt read as a strip of dirt)
    'sidewalk': ground(PAVE, PAVE_N, (0.92, 0.91, 0.89), 1.8, 0.10, 1.0, 0.25, 0.25),
    'promenade': ground(PAVE, PAVE_N, (0.86, 0.60, 0.50), 1.8, 0.10, 1.0, 0.4, 0.3),      # weathered red-brown block, not orange
    'granite': ground(PAVE, PAVE_N, (1.02, 1.02, 1.0), 2.6, 0.16, 0.8, 0.2, 0.15),
    'tactile': ground(PAVE, PAVE_N, (1.25, 0.95, 0.20), 0.6, 0.08, 1.4, 0.1, 0.1),
    'yard': ground(ASPH, ASPH_N, (0.95, 0.95, 0.93), 5.0, 0.08, 0.7, 0.5, 0.5),
    'sand': ground(TEX + 'sand.png', TEX + 'sand_nor.png', (1.0, 0.97, 0.92), 3.0, 0.04, 1.0, 0.25, 0.0, along=False),
    'grass': ground(GRASS, GRASS_N, (0.85, 0.95, 0.75), 2.5, 0.05, 1.0, 0.3, 0.0),
    'hill': ground(GRASS, GRASS_N, (0.42, 0.50, 0.38), 70.0, 0.02, 0.0, 0.6, 0.0, along=False),
    'paint_white': ground('', ASPH_N, (0.80, 0.80, 0.78), 4.0, 0.22, 0.6, 0.2, 0.5),
    'paint_yellow': ground('', ASPH_N, (0.82, 0.62, 0.10), 4.0, 0.22, 0.6, 0.2, 0.5),
    'paint_red': ground('', ASPH_N, (0.40, 0.14, 0.11), 4.0, 0.18, 0.9, 0.35, 0.5),
    'sea': ground('', SEA_N, (0.035, 0.14, 0.19), 26.0, 0.90, 0.55, 0.0, 0.0, along=False),
    # things with their own UVs (metres), tinted per vertex
    'stone': surface('', SLAB_N, (0.74, 0.74, 0.72), 0.16, bump=0.6, grime=0.5),          # grey granite; the scanned concretes are tan or green
    # three wall finishes; the colour comes per building, from the vertices
    'wall': surface('', SLAB_N, (1.0, 1.0, 1.0), 0.10, bump=0.3, grime=0.8),                                   # painted render
    'wall_tile': surface(TEX + 'panel.png', TEX + 'panel_nor.png', (1.0, 1.0, 1.0), 0.28, bump=1.0, grime=0.6),   # stone or tile panels
    'wall_brick': surface(KOR + 'red_brick_diff_2k.jpg', SLAB_N, (1.25, 1.2, 1.15), 0.08, bump=0.5, grime=0.5),
    'glass': surface('', '', (0.50, 0.55, 0.60), 0.96, 0.88),      # tinted, mirror-like: daylight glass shows the sky and the street
    'frame': surface('', '', (1, 1, 1), 0.55, 0.6),
    'signs': surface(TEX + 'signs.png', '', (1, 1, 1), 0.30, grime=0.2),
    'signs_v': surface(TEX + 'signs_v.png', '', (1, 1, 1), 0.30, grime=0.2),
    'boards': surface(TEX + 'boards.png', '', (1, 1, 1), 0.20, grime=0.2),
    'ac': surface(TEX + 'ac.png', '', (1, 1, 1), 0.30, grime=0.5),
    'grate': surface(TEX + 'grate.png', '', (1, 1, 1), 0.40, 0.5, shadows=False),
    'roadsigns': surface(TEX + 'roadsigns.png', '', (1, 1, 1), 0.45),
    'fabric': surface('', '', (1, 1, 1), 0.04, grime=0.3),
    'wood': surface(WOOD, WOOD_N, (1.0, 0.95, 0.9), 0.25),
    'metal': surface('', '', (0.24, 0.26, 0.28), 0.50, 0.4),        # dark grey painted steel (near-black metal read as a silhouette)
    'painted': surface('', '', (1, 1, 1), 0.40, 0.2, grime=0.3),          # painted steel: poles, pipes, cabinets
    'iron': surface('', CONC_N, (0.20, 0.20, 0.21), 0.35, 0.6),
    'windows': surface(TEX + 'windows.png', '', (1, 1, 1), 0.85, 0.1, alpha=True, shadows=False, grime=0.3),
    'roof': surface(CONC, CONC_N, (0.80, 0.80, 0.78), 0.06, shadows=False),
    'promenade2': ground(PAVE, PAVE_N, (0.80, 0.80, 0.79), 1.8, 0.10, 1.0, 0.3, 0.25),
    'asphalt_patch': ground(ASPH, ASPH_N, (0.545, 0.545, 0.565), 3.1, 0.20, 1.0, 0.4, 0.3),   # newer, darker asphalt: trench repairs
    'bridge': surface('', '', (0.80, 0.81, 0.82), 0.2, shadows=False),
    'landmark': surface('', '', (1, 1, 1), 0.55, 0.0, grime=0.05, emit=0.4),      # the lettering: glossy paint, lit from inside a little
}


def proj(lat, lon):
    return ((lon - 129.06) * 111320.0 * math.cos(math.radians(35.12)), (lat - 35.12) * 110574.0)


def polys(g):
    if g.is_empty:
        return []
    if g.geom_type == 'Polygon':
        return [g] if g.area > 0.02 else []
    return [p for q in getattr(g, 'geoms', []) for p in polys(q)]


def lines(g):
    if g.is_empty:
        return []
    if g.geom_type == 'LineString':
        return [g]
    return [l for q in getattr(g, 'geoms', []) for l in lines(q)]


def flat(y):
    return lambda a: np.full(len(a), y)


class Mesh:
    """Triangles of one material. Ground materials need positions only; surface materials carry UVs (metres) and colours."""

    def __init__(self, uv):
        self.has_uv = uv
        self.v, self.uv, self.c, self.t = [], [], [], []

    def _add(self, pts, uvs, col):
        n = len(self.v) // 3
        for p in pts:
            self.v += [round(p[0], 3), round(p[1], 3), round(p[2], 3)]
        if self.has_uv:
            for u in uvs:
                self.uv += [round(u[0], 4), round(u[1], 4)]
            for _ in pts:
                self.c += [round(col[0], 3), round(col[1], 3), round(col[2], 3)]
        return n

    def quad(self, p0, p1, p2, p3, out, uv=((0, 0), (1, 0), (1, 1), (0, 1)), col=(1, 1, 1)):
        """A quad that faces `out` (Unity front faces: cross(b - a, c - a) points at the viewer)."""
        ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        n = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)
        pts, uvs = [p0, p1, p2, p3], list(uv)
        if n[0] * out[0] + n[1] * out[1] + n[2] * out[2] < 0:
            pts, uvs = [p0, p3, p2, p1], [uv[0], uv[3], uv[2], uv[1]]
        i = self._add(pts, uvs, col)
        self.t += [i, i + 1, i + 2, i, i + 2, i + 3]

    def quad2(self, p0, p1, p2, p3, out, uv=((0, 0), (1, 0), (1, 1), (0, 1)), col=(1, 1, 1)):
        self.quad(p0, p1, p2, p3, out, uv, col)
        self.quad(p0, p1, p2, p3, (-out[0], -out[1], -out[2]), uv, col)

    def polygon(self, poly, y_of, col=(1, 1, 1), uvscale=3.0):
        for p in polys(poly):
            rings = [list(p.exterior.coords)[:-1]] + [list(h.coords)[:-1] for h in p.interiors]
            pts, ends = [], []
            for r in rings:
                pts += r
                ends.append(len(pts))
            if len(pts) < 3:
                continue
            arr = np.array(pts, dtype=np.float64)
            idx = mapbox_earcut.triangulate_float64(arr, np.array(ends, dtype=np.uint32))
            ys = y_of(arr)
            i0 = self._add([(arr[i][0], float(ys[i]), arr[i][1]) for i in range(len(arr))], [(a[0] / uvscale, a[1] / uvscale) for a in arr], col)
            for k in range(0, len(idx), 3):
                a, b, c = int(idx[k]), int(idx[k + 1]), int(idx[k + 2])
                if (arr[b][0] - arr[a][0]) * (arr[c][1] - arr[a][1]) - (arr[b][1] - arr[a][1]) * (arr[c][0] - arr[a][0]) > 0:
                    b, c = c, b
                self.t += [i0 + a, i0 + b, i0 + c]

    def walls(self, poly, y0, y1, col=(1, 1, 1), uvscale=3.0):
        """Vertical faces around a polygon, facing out of it."""
        for p in polys(poly):
            p = orient(p, 1.0)
            for ring in [p.exterior] + list(p.interiors):
                c = list(ring.coords)
                s = 0.0
                for (ax, az), (bx, bz) in zip(c, c[1:]):
                    L = math.hypot(bx - ax, bz - az)
                    if L < 1e-4:
                        continue
                    out = ((bz - az) / L, 0.0, -(bx - ax) / L)
                    self.quad((ax, y0, az), (bx, y0, bz), (bx, y1, bz), (ax, y1, az), out,
                              ((s / uvscale, y0 / uvscale), ((s + L) / uvscale, y0 / uvscale), ((s + L) / uvscale, y1 / uvscale), (s / uvscale, y1 / uvscale)), col)
                    s += L

    def obox(self, cx, cz, ux, uz, hl, hw, y0, y1, col=(1, 1, 1), uvscale=1.5, top=True, bottom=False):
        """A box with its long axis along (ux, uz)."""
        px, pz = -uz, ux
        c = [(cx + ux * a * hl + px * b * hw, cz + uz * a * hl + pz * b * hw) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        self.walls(Polygon(c), y0, y1, col, uvscale)
        if top:
            self.polygon(Polygon(c), flat(y1), col, uvscale)
        if bottom:
            self.quad((c[0][0], y0, c[0][1]), (c[1][0], y0, c[1][1]), (c[2][0], y0, c[2][1]), (c[3][0], y0, c[3][1]), (0, -1, 0), col=col)

    def lathe(self, cx, cz, profile, n=12, col=(1, 1, 1)):
        """A round thing turned about a vertical axis: profile = [(radius, y), ...] from the bottom up. The rings share their
        vertices, so Unity shades it smooth (separate quads showed every facet); repeat a profile point for a hard edge."""
        i = len(self.v) // 3
        pts, uvs = [], []
        for r, y in profile:
            for k in range(n):
                a = 2 * math.pi * k / n
                pts.append((cx + r * math.cos(a), y, cz + r * math.sin(a)))
                uvs.append((k / n * max(r, 0.05) * 6.3, y))
        self._add(pts, uvs, col)
        for j in range(len(profile) - 1):
            if profile[j] == profile[j + 1]:
                continue
            lo, hi = i + j * n, i + (j + 1) * n
            for k in range(n):
                k1 = (k + 1) % n
                self.t += [lo + k, hi + k1, lo + k1, lo + k, hi + k, hi + k1]

    def frustum(self, cx, cz, r0, r1, y0, y1, n=10, col=(1, 1, 1), cap=True):
        self.lathe(cx, cz, [(r0, y0), (r1, y1)], n, col)
        if cap:
            self.polygon(Point(cx, cz).buffer(r1, quad_segs=max(2, n // 4)), flat(y1), col, 1.0)


class Face:
    """A wall plane: s runs along it from (ax, az), y up from y0, d out of the wall."""

    def __init__(self, ax, az, bx, bz, y0):
        self.L = math.hypot(bx - ax, bz - az)
        self.ax, self.az, self.y0 = ax, az, y0
        self.ux, self.uz = (bx - ax) / self.L, (bz - az) / self.L
        self.nx, self.nz = self.uz, -self.ux              # outward for a counter-clockwise footprint
        self.out = (self.nx, 0.0, self.nz)

    def P(self, s, y, d=0.0):
        return (self.ax + self.ux * s + self.nx * d, self.y0 + y, self.az + self.uz * s + self.nz * d)

    def q(self, m, s0, s1, y0, y1, d=0.0, col=(1, 1, 1), uv=None, both=False):
        if s1 - s0 < 1e-3 or y1 - y0 < 1e-3:
            return
        uv = uv or ((s0 / 3.0, y0 / 3.0), (s1 / 3.0, y0 / 3.0), (s1 / 3.0, y1 / 3.0), (s0 / 3.0, y1 / 3.0))
        (m.quad2 if both else m.quad)(self.P(s0, y0, d), self.P(s1, y0, d), self.P(s1, y1, d), self.P(s0, y1, d), self.out, uv, col)

    def sides(self, m, s0, s1, y0, y1, d0, d1, col=(1, 1, 1), inward=False):
        """The four faces between depths d0 and d1 around the rectangle: a box's sides (inward=False) or a recess's reveals."""
        k = -1.0 if inward else 1.0
        u, up = (self.ux * k, 0.0, self.uz * k), (0.0, k, 0.0)
        m.quad(self.P(s0, y0, d0), self.P(s0, y0, d1), self.P(s0, y1, d1), self.P(s0, y1, d0), (-u[0], 0, -u[2]), col=col)
        m.quad(self.P(s1, y0, d0), self.P(s1, y0, d1), self.P(s1, y1, d1), self.P(s1, y1, d0), u, col=col)
        m.quad(self.P(s0, y1, d0), self.P(s1, y1, d0), self.P(s1, y1, d1), self.P(s0, y1, d1), up, col=col)
        m.quad(self.P(s0, y0, d0), self.P(s1, y0, d0), self.P(s1, y0, d1), self.P(s0, y0, d1), (0.0, -k, 0.0), col=col)

    def box(self, m, s0, s1, y0, y1, d0, d1, col=(1, 1, 1), uv=None, front=None):
        # the front may go to another material (a sign)
        self.q(front or m, s0, s1, y0, y1, d1, col if front is None else (1, 1, 1), uv)
        self.sides(m, s0, s1, y0, y1, d0, d1, col)


# ------------------------------------------------------------------ textures made here

def font(size):
    return ImageFont.truetype('C:/Windows/Fonts/NotoSansKR-Bold.ttf', size)


H_WORDS = ['카페', '편의점', '횟집', '조개구이', '호텔', '약국', '부동산', '치킨', '노래방', '미용실', '분식', '돼지국밥', '베이커리', '펍', '서핑숍', '사진관',
           '꽃집', '안경', '마트', '해물탕', '밀면', '커피', '피자', '게스트하우스', '당구장', '네일', '세탁', '식당', '포차', '와인바', '아이스크림', '기념품']
V_WORDS = ['카페', '노래방', '호텔', '약국', '횟집', '치킨', '미용실', '당구장']
# the small second line of a sign: what the trade sells, never a name
SUB = {'카페': 'COFFEE · DESSERT', '편의점': '24H', '횟집': '활어회 · 물회', '조개구이': '구이 · 찜', '호텔': 'HOTEL', '약국': 'PHARMACY', '부동산': '매매 · 전세 · 월세',
       '치킨': 'CHICKEN & BEER', '노래방': '2F', '미용실': 'HAIR', '분식': '김밥 · 떡볶이', '돼지국밥': '수육 · 순대', '베이커리': 'BAKERY', '펍': 'PUB',
       '서핑숍': 'SURF', '사진관': 'PHOTO', '꽃집': 'FLOWER', '안경': '렌즈 · 선글라스', '마트': 'MART', '해물탕': '아구찜 · 탕', '밀면': '냉면 · 만두',
       '커피': 'TAKE OUT', '피자': 'PIZZA', '게스트하우스': 'GUESTHOUSE', '당구장': 'BILLIARDS', '네일': 'NAIL · 속눈썹', '세탁': '수선 · 드라이',
       '식당': '백반 · 찌개', '포차': '안주 일체', '와인바': 'WINE', '아이스크림': 'ICE CREAM', '기념품': 'GIFT SHOP'}
SIGN_COLOURS = [((24, 60, 120), (255, 255, 255)), ((250, 250, 245), (30, 30, 30)), ((190, 30, 35), (255, 255, 255)), ((30, 30, 32), (240, 200, 60)),
                ((240, 185, 30), (40, 30, 20)), ((20, 110, 80), (255, 255, 255)), ((235, 235, 230), (190, 40, 40)), ((70, 45, 30), (245, 235, 215)),
                ((250, 250, 250), (20, 90, 160)), ((225, 120, 30), (255, 255, 255)), ((55, 60, 70), (255, 255, 255)), ((130, 30, 90), (255, 240, 240))]


def make_textures():
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(4)
    # shop signs: 4 x 8 cells of 512 x 160. Generic trade words only, no business names.
    img = Image.new('RGB', (2048, 1280))
    d = ImageDraw.Draw(img)
    for i, word in enumerate(H_WORDS):
        x, y = (i % 4) * 512, (i // 4) * 160
        bg, fg = SIGN_COLOURS[(i * 5 + 1) % len(SIGN_COLOURS)]
        d.rectangle((x, y, x + 511, y + 159), fill=bg)
        d.rectangle((x + 5, y + 5, x + 506, y + 154), outline=tuple(int(c * 0.78) for c in bg), width=4)
        sub = SUB.get(word, '')
        layout = i % 3              # 0: centred with a line below, 1: a colour block on the left, 2: plain centred
        left = x + (150 if layout == 1 else 0)
        room = 512 - (150 if layout == 1 else 0)
        size = 84 if sub else 100
        while size > 30 and d.textlength(word, font=font(size)) > room - 70:
            size -= 6
        w = d.textlength(word, font=font(size))
        cy = y + (64 if sub else 80)
        d.text((left + room / 2 - w / 2, cy - size * 0.72), word, fill=fg, font=font(size))
        if layout == 1:
            d.rectangle((x + 14, y + 14, x + 136, y + 145), fill=fg)
            ch = word[0]
            cw = d.textlength(ch, font=font(88))
            d.text((x + 75 - cw / 2, y + 80 - 88 * 0.72), ch, fill=bg, font=font(88))
        if sub:
            small = ImageFont.truetype('C:/Windows/Fonts/NotoSansKR-Regular.ttf', 30)
            sw = d.textlength(sub, font=small)
            if layout == 0:
                d.line((left + room / 2 - 150, y + 112, left + room / 2 + 150, y + 112), fill=fg, width=2)
            d.text((left + room / 2 - sw / 2, y + 114), sub, fill=fg, font=small)
    img.save(TEX_DIR / 'signs.png')

    # sandwich boards on the sidewalk: 4 x 2 cells of 128 x 192
    img = Image.new('RGB', (512, 384))
    d = ImageDraw.Draw(img)
    for i, (text, bg, fg) in enumerate([('OPEN', (30, 32, 34), (240, 235, 220)), ('오늘의\n메뉴', (30, 60, 45), (245, 240, 225)), ('COFFEE', (240, 236, 226), (60, 40, 30)),
                                        ('런치\n세트', (190, 40, 40), (255, 255, 255)), ('SALE', (245, 205, 40), (30, 30, 30)), ('포장\n가능', (245, 245, 240), (20, 80, 150)),
                                        ('생맥주', (40, 40, 44), (245, 200, 70)), ('아침\n식사', (235, 230, 215), (40, 40, 40))]):
        x, y = (i % 4) * 128, (i // 4) * 192
        d.rectangle((x, y, x + 127, y + 191), fill=bg)
        d.rectangle((x + 5, y + 5, x + 122, y + 186), outline=fg, width=2)
        rows = text.split('\n')
        size = 44 if max(len(r) for r in rows) <= 3 else 30
        for k, r in enumerate(rows):
            w = d.textlength(r, font=font(size))
            d.text((x + 64 - w / 2, y + 96 - len(rows) * size * 0.62 + k * size * 1.2 - size * 0.1), r, fill=fg, font=font(size))
    img.save(TEX_DIR / 'boards.png')

    # wall panels 0.75 x 0.375 m in running bond (the UVs are 3 m per tile), with grooved joints
    n = 512
    alb = np.full((n, n), 244.0)
    hgt = np.ones((n, n))
    pr = np.random.default_rng(8)
    for r in range(8):
        off = 64 if r % 2 else 0
        for c in range(4):
            x0 = (c * 128 + off) % n
            xs = np.arange(x0, x0 + 128) % n
            alb[r * 64:(r + 1) * 64, xs] += pr.uniform(-7, 5)
        alb[r * 64:r * 64 + 1, :] = 214
        hgt[r * 64:r * 64 + 3, :] = 0
        for c in range(4):
            x0 = (c * 128 + off) % n
            alb[r * 64:(r + 1) * 64, x0:x0 + 1] = 214
            hgt[r * 64:(r + 1) * 64, np.arange(x0, x0 + 3) % n] = 0
    Image.fromarray(np.stack([alb] * 3, axis=2).clip(0, 255).astype(np.uint8)).save(TEX_DIR / 'panel.png')
    hb = (hgt + np.roll(hgt, 1, 0) + np.roll(hgt, -1, 0) + np.roll(hgt, 1, 1) + np.roll(hgt, -1, 1)) / 5.0
    gx, gy = (np.roll(hb, -1, 1) - np.roll(hb, 1, 1)) * 1.2, (np.roll(hb, -1, 0) - np.roll(hb, 1, 0)) * 1.2
    gz = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    Image.fromarray((np.stack([-gx * gz * 0.5 + 0.5, gy * gz * 0.5 + 0.5, gz * 0.5 + 0.5], axis=2) * 255).astype(np.uint8)).save(TEX_DIR / 'panel_nor.png')

    # an air conditioner's outdoor unit, seen from the front
    img = Image.new('RGB', (256, 192), (222, 222, 216))
    d = ImageDraw.Draw(img)
    d.rectangle((2, 2, 253, 189), outline=(170, 170, 165), width=3)
    d.ellipse((18, 22, 166, 170), fill=(60, 62, 64), outline=(150, 150, 146), width=4)
    for r in range(10, 74, 9):
        d.ellipse((92 - r, 96 - r, 92 + r, 96 + r), outline=(118, 120, 122), width=2)
    for k in range(8):
        a = k * math.pi / 4
        d.line((92, 96, 92 + 72 * math.cos(a), 96 + 72 * math.sin(a)), fill=(118, 120, 122), width=2)
    d.ellipse((80, 84, 104, 108), fill=(150, 150, 146))
    for yy in range(30, 165, 12):
        d.line((184, yy, 242, yy), fill=(175, 175, 170), width=3)
    img.save(TEX_DIR / 'ac.png')

    # a gutter grate
    img = Image.new('RGB', (128, 192), (58, 58, 60))
    d = ImageDraw.Draw(img)
    d.rectangle((1, 1, 126, 190), outline=(92, 92, 94), width=5)
    for yy in range(16, 180, 20):
        d.rectangle((16, yy, 111, yy + 9), fill=(14, 14, 15))
    img.save(TEX_DIR / 'grate.png')

    # road signs, four discs: keep right, 30, no parking, straight on
    img = Image.new('RGB', (512, 128), (120, 120, 120))
    d = ImageDraw.Draw(img)
    blue, red = (20, 80, 170), (205, 30, 35)
    d.ellipse((2, 2, 125, 125), fill=blue, outline=(240, 240, 240), width=4)
    d.polygon([(40, 36), (84, 80), (84, 54), (96, 54), (96, 100), (50, 100), (50, 88), (76, 88), (32, 44)], fill=(255, 255, 255))
    d.ellipse((130, 2, 253, 125), fill=(250, 250, 250), outline=red, width=14)
    w = d.textlength('30', font=font(62))
    d.text((192 - w / 2, 64 - 62 * 0.72), '30', fill=(20, 20, 20), font=font(62))
    d.ellipse((258, 2, 381, 125), fill=blue, outline=red, width=13)
    d.line((282, 26, 358, 102), fill=red, width=13)
    d.ellipse((386, 2, 509, 125), fill=blue, outline=(240, 240, 240), width=4)
    d.polygon([(448, 22), (478, 58), (458, 58), (458, 104), (438, 104), (438, 58), (418, 58)], fill=(255, 255, 255))
    img.save(TEX_DIR / 'roadsigns.png')
    img = Image.new('RGB', (1024, 512))
    d = ImageDraw.Draw(img)
    for i, word in enumerate(V_WORDS):
        x = i * 128
        bg, fg = SIGN_COLOURS[(i * 7 + 2) % len(SIGN_COLOURS)]
        d.rectangle((x, 0, x + 127, 511), fill=bg)
        d.rectangle((x + 5, 5, x + 122, 506), outline=tuple(int(c * 0.8) for c in bg), width=3)
        size = min(92, int(440 / len(word)))
        for k, ch in enumerate(word):
            w = d.textlength(ch, font=font(size))
            d.text((x + 64 - w / 2, 256 - len(word) * size * 0.62 + k * size * 1.24 - size * 0.2), ch, fill=fg, font=font(size))
    img.save(TEX_DIR / 'signs_v.png')

    def noise(n, beta, seed):
        f = np.fft.fft2(np.random.default_rng(seed).standard_normal((n, n)))
        k = np.sqrt(np.fft.fftfreq(n)[:, None] ** 2 + np.fft.fftfreq(n)[None, :] ** 2)
        k[0, 0] = 1.0
        o = np.real(np.fft.ifft2(f / k ** beta))
        return (o - o.min()) / (o.max() - o.min())
    n = 1024
    low, mid, fine = noise(n, 2.2, 1), noise(n, 1.2, 2), noise(n, 0.2, 3)
    shade = 0.80 + 0.22 * low + 0.10 * (mid - 0.5) + 0.16 * (fine - 0.5)
    rgb = np.stack([0.78 * shade, 0.69 * shade, 0.53 * shade], axis=2)
    Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).save(TEX_DIR / 'sand.png')
    h = 0.55 * mid + 0.35 * noise(n, 1.6, 5) + 0.10 * fine
    dx, dy = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 14.0, (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 14.0
    nz = 1.0 / np.sqrt(dx * dx + dy * dy + 1.0)
    nor = np.stack([(-dx * nz) * 0.5 + 0.5, (dy * nz) * 0.5 + 0.5, nz * 0.5 + 0.5], axis=2)
    Image.fromarray((np.clip(nor, 0, 1) * 255).astype(np.uint8)).save(TEX_DIR / 'sand_nor.png')

    # distant facades: 4 x 4 windows per tile, alpha = how glossy (the glass)
    img = Image.new('RGBA', (512, 512), (232, 230, 226, 30))
    d = ImageDraw.Draw(img)
    for r in range(4):
        d.rectangle((0, r * 128 + 118, 511, r * 128 + 127), fill=(205, 203, 198, 30))
        for c in range(4):
            v = rng.randint(-14, 22)
            d.rectangle((c * 128 + 16, r * 128 + 26, c * 128 + 111, r * 128 + 100), fill=(52 + v, 64 + v, 76 + v, 235))
            d.rectangle((c * 128 + 16, r * 128 + 26, c * 128 + 111, r * 128 + 100), outline=(150, 152, 155, 120), width=3)
            d.line((c * 128 + 63, r * 128 + 26, c * 128 + 63, r * 128 + 100), fill=(150, 152, 155, 120), width=3)
    img.save(TEX_DIR / 'windows.png')


# ------------------------------------------------------------------ buildings beside the road

WALLS = [(0.80, 0.78, 0.74), (0.70, 0.69, 0.66), (0.60, 0.60, 0.61), (0.76, 0.70, 0.60), (0.48, 0.49, 0.52), (0.84, 0.84, 0.82), (0.44, 0.40, 0.36), (0.62, 0.50, 0.42),
         (0.30, 0.31, 0.33), (0.72, 0.74, 0.76), (0.55, 0.36, 0.30)]
FABRIC = [(0.70, 0.12, 0.12), (0.12, 0.25, 0.45), (0.12, 0.38, 0.25), (0.85, 0.82, 0.74), (0.85, 0.50, 0.12), (0.16, 0.16, 0.17)]


def sign_uv(i):
    c, r = i % 4, i // 4
    return ((c / 4, 1 - (r + 1) / 8), ((c + 1) / 4, 1 - (r + 1) / 8), ((c + 1) / 4, 1 - r / 8), (c / 4, 1 - r / 8))


def window(M, F, s0, s1, y0, y1, depth, rng, frame_col, mull=1.4):
    """A recessed window: reveals, glass, frame strips."""
    F.sides(M['wall'], s0, s1, y0, y1, 0.0, -depth, F.col, inward=True)
    g = rng.choice([(1, 1, 1), (0.8, 0.9, 1.0), (1.1, 1.05, 0.95), (0.7, 0.75, 0.8), (1.2, 1.1, 0.9)])
    F.q(M['glass'], s0, s1, y0, y1, -depth, g)
    d, w = -depth + 0.025, 0.055
    for a, b, c, e in ((s0, s1, y0, y0 + w), (s0, s1, y1 - w, y1), (s0, s0 + w, y0, y1), (s1 - w, s1, y0, y1)):
        F.q(M['frame'], a, b, c, e, d, frame_col)
    n = max(1, int(round((s1 - s0) / mull)))
    for k in range(1, n):
        x = s0 + (s1 - s0) * k / n
        F.q(M['frame'], x - w / 2, x + w / 2, y0, y1, d, frame_col)


def storefront(M, F, s0, s1, G, rng, base_col, frame_col):
    pier, depth, head = 0.24, 0.14, 2.85
    for a, b in ((s0, s0 + pier), (s1 - pier, s1)):
        F.q(M['base'], a, b, 0.0, G, 0.0, base_col)
    a, b = s0 + pier, s1 - pier
    F.q(M['base'], a, b, head, head + 0.2, 0.0, base_col)
    F.q(M['base'], a, b, G - 0.14, G, 0.0, base_col)
    i = rng.randrange(32)
    F.box(M['frame'], a + 0.05, b - 0.05, head + 0.2, G - 0.14, 0.0, 0.16, (0.12, 0.12, 0.13), sign_uv(i), M['signs'])
    F.sides(M['base'], a, b, 0.0, head, 0.0, -depth, base_col, inward=True)
    door = None
    if b - a > 2.6:
        k = rng.choice([0.0, 1.0, 0.5])
        door = a + (b - a - 1.0) * k
    g = rng.choice([(1, 1, 1), (1.2, 1.1, 0.9), (0.9, 1.0, 1.1), (1.25, 1.15, 0.95), (0.75, 0.8, 0.85)])
    w, d = 0.06, -depth + 0.03
    spans = [(a, b)] if door is None else [(a, door), (door + 1.0, b)]
    for u0, u1 in spans:
        if u1 - u0 < 0.25:
            continue
        F.q(M['stone'], u0, u1, 0.0, 0.32, -depth + 0.02, (0.55, 0.55, 0.56))
        F.q(M['glass'], u0, u1, 0.32, head, -depth, g)
        for x0, x1, y0, y1 in ((u0, u1, 0.32, 0.32 + w), (u0, u1, head - w, head), (u0, u0 + w, 0.32, head), (u1 - w, u1, 0.32, head), (u0, u1, 2.3, 2.3 + w)):
            F.q(M['frame'], x0, x1, y0, y1, d, frame_col)
        n = max(1, int(round((u1 - u0) / 1.6)))
        for k in range(1, n):
            x = u0 + (u1 - u0) * k / n
            F.q(M['frame'], x - w / 2, x + w / 2, 0.32, head, d, frame_col)
    if door is not None:
        F.q(M['glass'], door, door + 1.0, 0.0, head, -depth, g)
        for x0, x1, y0, y1 in ((door, door + 1.0, 2.25, 2.25 + w), (door, door + w, 0.0, head), (door + 1.0 - w, door + 1.0, 0.0, head), (door, door + 1.0, 0.0, 0.1)):
            F.q(M['frame'], x0, x1, y0, y1, d, frame_col)
        F.box(M['frame'], door + 0.80, door + 0.84, 0.85, 1.45, d, d + 0.06, (0.75, 0.75, 0.76))
    if rng.random() < 0.3:      # a fabric awning with a valance
        col = rng.choice(FABRIC)
        p = [F.P(a, head + 0.15, 0.16), F.P(b, head + 0.15, 0.16), F.P(b, head - 0.3, 1.25), F.P(a, head - 0.3, 1.25)]
        M['fabric'].quad2(p[0], p[1], p[2], p[3], (F.nx * 0.4, 1.0, F.nz * 0.4), col=col)
        F.q(M['fabric'], a, b, head - 0.5, head - 0.3, 1.25, col, both=True)


def building(M, poly, storeys, rng, centre, near_front):
    """A building beside the road, modelled: shop fronts toward the road, recessed windows, signs, parapet."""
    poly = orient(poly.simplify(0.5), 1.0)
    floors = max(1, int(round(storeys)))
    G = 4.2 if floors > 1 else 3.8
    H = G + (floors - 1) * FLOOR
    col = rng.choice(WALLS)
    k = rng.choice([0.55, 0.7, 0.85, 1.0])       # one factor for the three channels (per channel it made pastel pink and lilac bases)
    base_col = tuple(c * k for c in col)
    frame_col = rng.choice([(0.10, 0.10, 0.11), (0.16, 0.16, 0.17), (0.80, 0.80, 0.80), (0.30, 0.22, 0.16)])
    style = 'commercial' if floors <= 10 else rng.choice(['tower', 'balcony'])
    # the finish of this building's walls: painted render, stone/tile panels, or (low buildings) brick
    finish = rng.choice(['wall', 'wall_tile', 'wall_tile', 'wall_brick'] if floors <= 6 else ['wall', 'wall_tile', 'wall_tile'])
    if finish == 'wall_brick':
        col, base_col = rng.choice([(0.95, 0.92, 0.9), (0.8, 0.74, 0.7), (1.0, 0.98, 0.95)]), (0.5, 0.5, 0.5)
    M = dict(M, wall=M[finish], base=M['wall_tile'])
    c = list(poly.exterior.coords)
    for (ax, az), (bx, bz) in zip(c, c[1:]):
        if math.hypot(bx - ax, bz - az) < 0.3:
            continue
        F = Face(ax, az, bx, bz, BASE)
        F.col = col
        mid = Point((ax + bx) / 2, (az + bz) / 2)
        if F.L < 2.2:
            F.q(M['wall'], 0.0, F.L, 0.0, H, 0.0, col)
            continue
        on = centre.interpolate(centre.project(mid))
        toward = ((on.x - mid.x) * F.nx + (on.y - mid.y) * F.nz) / max(0.01, mid.distance(on))
        front = near_front and toward > 0.45 and mid.distance(on) < 26.0
        margin = 0.35
        nb = max(1, int(round((F.L - 2 * margin) / 5.2)))
        bw = (F.L - 2 * margin) / nb
        for a, b in ((0.0, margin), (F.L - margin, F.L)):
            F.q(M['wall'], a, b, 0.0, H, 0.0, col)
        for k in range(nb):
            s0, s1 = margin + k * bw, margin + (k + 1) * bw
            if front:
                storefront(M, F, s0, s1, G, rng, base_col, frame_col)
            else:
                F.q(M['base'], s0, s1, 0.0, G, 0.0, base_col)
            for f in range(1, floors):
                y = G + (f - 1) * FLOOR
                if style == 'commercial':
                    p = min(0.5, bw * 0.18)
                    F.q(M['wall'], s0, s0 + p, y, y + FLOOR, 0.0, col)
                    F.q(M['wall'], s1 - p, s1, y, y + FLOOR, 0.0, col)
                    F.q(M['wall'], s0 + p, s1 - p, y, y + 0.95, 0.0, col)
                    F.q(M['wall'], s0 + p, s1 - p, y + 2.7, y + FLOOR, 0.0, col)
                    window(M, F, s0 + p, s1 - p, y + 0.95, y + 2.7, 0.17, rng, frame_col)
                    if front and f <= 3 and rng.random() < 0.4:
                        F.box(M['frame'], s0 + p + 0.1, s1 - p - 0.1, y + 0.08, y + 0.86, 0.0, 0.1, (0.12, 0.12, 0.13), sign_uv(rng.randrange(32)), M['signs'])
                        signed = True
                    else:
                        signed = False
                    if front and f in (1, 2) and rng.random() < 0.22:      # a sign board standing out from the wall, in a steel frame
                        i = rng.randrange(8)
                        uv = ((i / 8, 0), ((i + 1) / 8, 0), ((i + 1) / 8, 1), (i / 8, 1))
                        for e, out, uvs in ((-0.045, (-F.ux, 0.0, -F.uz), uv), (0.045, (F.ux, 0.0, F.uz), (uv[1], uv[0], uv[3], uv[2]))):   # readable from both sides
                            sx = s0 + 0.12 + e
                            M['signs_v'].quad(F.P(sx, y + 0.2, 0.1), F.P(sx, y + 0.2, 0.78), F.P(sx, y + 3.0, 0.78), F.P(sx, y + 3.0, 0.1), out, uvs)
                        F.box(M['frame'], s0 + 0.085, s0 + 0.155, y + 0.2, y + 3.0, 0.1, 0.785, (0.2, 0.2, 0.21))
                        for yy in (y + 0.5, y + 2.7):
                            F.box(M['frame'], s0 + 0.09, s0 + 0.15, yy, yy + 0.05, 0.0, 0.1, (0.2, 0.2, 0.21))
                    if not signed and rng.random() < (0.3 if front else 0.45):      # an air conditioner's outdoor unit on brackets under the window
                        u0 = s0 + p + rng.uniform(0.1, max(0.11, s1 - s0 - 2 * p - 1.0))
                        F.box(M['frame'], u0, u0 + 0.82, y + 0.22, y + 0.80, 0.06, 0.38, (0.80, 0.80, 0.78), ((0, 0), (1, 0), (1, 1), (0, 1)), M['ac'])
                        F.box(M['frame'], u0 + 0.05, u0 + 0.77, y + 0.17, y + 0.22, 0.0, 0.4, (0.3, 0.3, 0.31))
                else:
                    F.q(M['wall'], s0, s1, y, y + 0.85, 0.0, col)
                    F.q(M['wall'], s0, s1, y + FLOOR - 0.28, y + FLOOR, 0.0, col)
                    g = rng.choice([(0.86, 1.0, 1.08), (0.92, 1.03, 1.1), (0.8, 0.92, 1.0)])
                    F.q(M['glass'], s0, s1, y + 0.85, y + FLOOR - 0.28, -0.05, g)
                    n = max(1, int(round(bw / 1.3)))
                    for j in range(n + 1):
                        x = s0 + bw * j / n
                        F.q(M['frame'], max(s0, x - 0.035), min(s1, x + 0.035), y + 0.85, y + FLOOR - 0.28, 0.0, frame_col)
                    if style == 'balcony' and toward > 0.2:
                        F.box(M['wall'], s0, s1, y - 0.14, y + 0.03, 0.0, 1.15, (0.92, 0.92, 0.90))
                        F.q(M['glass'], s0, s1, y + 0.03, y + 1.05, 1.12, (1.0, 1.08, 1.1), both=True)
        F.q(M['wall'], 0.0, F.L, H, H + 0.9, 0.0, col)
        F.q(M['wall'], 0.0, F.L, H, H + 0.9, -0.2, col, both=True)
        if style == 'commercial':                      # a slab edge at every floor: a shadow line across the facade
            band = tuple(v * 0.86 for v in col)
            for f in range(1, floors + 1):
                F.box(M['wall'], 0.0, F.L, G + (f - 1) * FLOOR - 0.16, G + (f - 1) * FLOOR, 0.0, 0.07, band)
            if rng.random() < 0.7:                     # a rainwater pipe down one corner
                F.box(M['painted'], 0.12, 0.22, 0.0, H, 0.0, 0.1, rng.choice([(0.62, 0.62, 0.62), (0.75, 0.74, 0.70), (0.35, 0.35, 0.36)]))
        if front and rng.random() < 0.55:              # a sandwich board on the sidewalk in front of the shops
            s, dist, i = rng.uniform(1.0, max(1.1, F.L - 1.0)), rng.uniform(1.0, 1.8), rng.randrange(8)
            uv = ((i % 4 / 4, 1 - (i // 4 + 1) / 2), ((i % 4 + 1) / 4, 1 - (i // 4 + 1) / 2), ((i % 4 + 1) / 4, 1 - i // 4 / 2), (i % 4 / 4, 1 - i // 4 / 2))
            for e in (-1.0, 1.0):
                M['boards'].quad2(F.P(s + e * 0.2, 0.0, dist - 0.25 * e), F.P(s + e * 0.2, 0.0, dist + 0.25 * e), F.P(s, 0.9, dist + 0.25 * e), F.P(s, 0.9, dist - 0.25 * e),
                                  (F.ux * e, 0.3, F.uz * e), (uv[1], uv[0], uv[3], uv[2]))   # (u swapped: it read mirrored from outside)
    M['roof'].polygon(poly, flat(BASE + H), (0.75, 0.75, 0.74))


# ------------------------------------------------------------------ the scene

def main():
    make_textures()
    rng = random.Random(1110)
    M = {k: Mesh(v['kind'] == 'surface') for k, v in MAT.items()}

    streets = json.loads((CONCEPTS / 'busan-slice-streets-osm.json').read_text(encoding='utf-8'))['elements']
    way = next(w for w in streets if w['id'] == ROAD_WAY)
    full = LineString([proj(p['lat'], p['lon']) for p in way['geometry']])
    a, b = full.project(Point(STRETCH[0])), full.project(Point(STRETCH[1]))
    lo, hi = max(0.0, a - MARGIN), min(full.length, b + MARGIN)
    centre = substring(full, lo, hi)
    centre = LineString([centre.interpolate(s).coords[0] for s in np.arange(0.0, centre.length, 4.0)] + [centre.coords[-1]])
    LEN = centre.length
    start = a - lo
    heading = math.atan2(centre.coords[-1][1] - centre.coords[0][1], centre.coords[-1][0] - centre.coords[0][0])   # angle of the road in the x-z plane
    s_mark = start + 250.0                                 # where the name letters stand (the landmark, below)

    def pose(s, off=0.0):
        """Point at distance s along the road, `off` metres to the right of travel (toward the sea); and the travel direction."""
        s = min(max(s, 0.0), LEN - 1.0)
        p, q = centre.interpolate(s), centre.interpolate(s + 1.0)
        ux, uz = q.x - p.x, q.y - p.y
        return p.x + uz * off, p.y - ux * off, ux, uz

    zone = centre.buffer(420.0, cap_style='flat')
    landcover = json.loads((CONCEPTS / 'busan-slice-landcover-osm.json').read_text(encoding='utf-8'))['elements']
    beach = unary_union([Polygon([proj(p['lat'], p['lon']) for p in e['geometry']]).buffer(0) for e in landcover
                         if e.get('tags', {}).get('natural') == 'beach' and len(e.get('geometry', [])) >= 3]).intersection(zone)
    land_side = centre.buffer(170.0, single_sided=True)
    sea_side = centre.buffer(-420.0, single_sided=True)
    road_main = centre.buffer(HALF, cap_style='flat')

    # side streets on the town side (광남로 xx번길): asphalt between the buildings, open onto the beach road
    alleys = []
    for w in streets:
        if w['id'] == ROAD_WAY or len(w.get('geometry', [])) < 2 or w.get('tags', {}).get('highway') not in ('residential', 'service', 'unclassified', 'living_street', 'tertiary'):
            continue
        ln = LineString([proj(p['lat'], p['lon']) for p in w['geometry']])
        if ln.intersects(land_side):
            alleys.append(ln.buffer(3.0, cap_style='flat'))
    alley_area = unary_union(alleys).intersection(land_side).difference(road_main) if alleys else Polygon()

    sidewalk = centre.buffer(12.0, single_sided=True).difference(road_main).difference(alley_area)
    yard = land_side.difference(road_main).difference(alley_area).difference(sidewalk)
    promenade = centre.buffer(-40.0, single_sided=True).difference(road_main).difference(beach)
    sand_all = beach.intersection(sea_side).difference(promenade).difference(road_main)
    step1 = sand_all.intersection(promenade.buffer(0.45))
    step2 = sand_all.intersection(promenade.buffer(0.90)).difference(step1)
    sand = sand_all.difference(step1).difference(step2)
    water = sea_side.difference(beach).difference(promenade).difference(road_main)

    # ---- carriageway
    inner = centre.buffer(HALF - 0.4, cap_style='flat')
    M['asphalt'].polygon(inner, flat(ROAD_Y))
    M['gutter'].polygon(road_main.difference(inner), flat(ROAD_Y + 0.004))
    M['asphalt_alley'].polygon(alley_area, flat(ROAD_Y))
    for off in (HALF + 0.1, -(HALF + 0.1)):               # kerb stones, 1 m long with open joints
        for s in np.arange(0.5, LEN, 1.0):
            x, z, ux, uz = pose(s, -off)
            if off > 0 and alley_area.buffer(0.3).contains(Point(x, z)):
                continue
            shade = rng.uniform(0.70, 0.84)
            M['stone'].obox(x, z, ux, uz, 0.492, 0.1, ROAD_Y - 0.05, BASE + 0.006, (shade, shade, shade * 0.99), 1.0)
    paint = [centre.buffer(0.075, cap_style='flat'), centre.offset_curve(HALF - 0.55).buffer(0.06, cap_style='flat'),
             centre.offset_curve(-(HALF - 0.55)).buffer(0.06, cap_style='flat')]
    M['paint_yellow'].polygon(unary_union(paint), flat(ROAD_Y + 0.008))
    arrow = Polygon([(-2.5, -0.15), (0.6, -0.15), (0.6, -0.5), (2.5, 0.0), (0.6, 0.5), (0.6, 0.15), (-2.5, 0.15)])
    for s in np.arange(start % 70.0 + 20.0, LEN - 10.0, 70.0):
        for off, turn in ((HALF / 2 - 0.1, 0.0), (-(HALF / 2 - 0.1), math.pi)):
            x, z, ux, uz = pose(s + (18.0 if turn else 0.0), off)
            M['paint_white'].polygon(affinity.translate(affinity.rotate(arrow, math.atan2(uz, ux) + turn, origin=(0, 0), use_radians=True), x, z), flat(ROAD_Y + 0.008))
    for k in range(int(LEN / 43.0)):                       # manhole covers
        x, z, _, _ = pose(20.0 + k * 43.0 + rng.uniform(-6, 6), rng.choice([-1.9, 1.7, 0.9, -0.8]))
        M['iron'].polygon(Point(x, z).buffer(0.34, quad_segs=5), flat(ROAD_Y + 0.006), (1, 1, 1), 0.3)
    # crossings at the mouths of the side streets: red surfacing, white bars, a stop line
    band = centre.buffer(HALF + 4.8, single_sided=True).difference(centre.buffer(HALF + 0.8, single_sided=True))
    for mouth in polys(alley_area.intersection(band)):
        if mouth.area < 6.0:
            continue
        M['paint_red'].polygon(mouth, flat(ROAD_Y + 0.006))
        s = centre.project(mouth.centroid)
        x, z, ux, uz = pose(s, 0.0)
        bars = []
        for k in np.arange(-6.0, 6.01, 0.9):
            cx, cz = x + ux * k, z + uz * k
            bars.append(LineString([(cx - uz * (HALF + 1.1), cz + ux * (HALF + 1.1)), (cx - uz * (HALF + 4.5), cz + ux * (HALF + 4.5))]).buffer(0.22, cap_style='flat'))
        M['paint_white'].polygon(unary_union(bars).intersection(mouth.buffer(-0.25)), flat(ROAD_Y + 0.011))
        stop = centre.buffer(HALF + 6.0, single_sided=True).difference(centre.buffer(HALF + 5.55, single_sided=True)).intersection(alley_area).intersection(mouth.buffer(3.0))
        M['paint_white'].polygon(stop, flat(ROAD_Y + 0.008))

    # ---- town side: sidewalk, tactile strip, yards
    M['sidewalk'].polygon(sidewalk, flat(BASE))
    M['stone'].walls(sidewalk, ROAD_Y - 0.02, BASE, (0.9, 0.9, 0.89), 1.0)
    tact = centre.buffer(HALF + 1.55, single_sided=True).difference(centre.buffer(HALF + 1.25, single_sided=True)).intersection(sidewalk)
    M['tactile'].polygon(tact, flat(BASE + 0.006))
    M['yard'].polygon(yard, flat(BASE - 0.02))
    M['stone'].walls(yard, ROAD_Y - 0.02, BASE - 0.02, (0.8, 0.8, 0.79), 1.0)

    # ---- sea side: promenade with a granite border, steps down to the sand
    border = promenade.intersection(centre.buffer(-(HALF + 1.1), single_sided=True)).union(promenade.difference(promenade.buffer(-0.5)))
    M['granite'].polygon(border, flat(BASE))
    # a grey band across the red paving every 14 m, as paving patterns go
    bands = unary_union([LineString([pose(s, HALF)[:2], pose(s, HALF + 45.0)[:2]]).buffer(0.55, cap_style='flat') for s in np.arange(7.0, LEN, 14.0)]).intersection(promenade).difference(border)
    M['promenade2'].polygon(bands, flat(BASE))
    M['promenade'].polygon(promenade.difference(border).difference(bands), flat(BASE))
    M['stone'].walls(promenade, BASE - 0.5, BASE, (0.95, 0.95, 0.93), 1.0)
    M['granite'].polygon(step1, flat(BASE - 0.15))
    M['stone'].walls(step1, BASE - 0.5, BASE - 0.15, (0.95, 0.95, 0.93), 1.0)
    M['granite'].polygon(step2, flat(BASE - 0.30))
    M['stone'].walls(step2, BASE - 0.5, BASE - 0.30, (0.95, 0.95, 0.93), 1.0)
    water_edge = water.difference(centre.buffer(40.0)).buffer(0.5)

    def sand_y(arr):
        return np.array([0.15 + (SAND_TOP - 0.15) * min(1.0, Point(x, z).distance(water_edge) / 14.0) for x, z in arr])
    minx, minz, maxx, maxz = sand.bounds
    for gx in np.arange(math.floor(minx / 8) * 8, maxx, 8.0):
        for gz in np.arange(math.floor(minz / 8) * 8, maxz, 8.0):
            M['sand'].polygon(sand.intersection(box(gx, gz, gx + 8, gz + 8)), sand_y)
    M['sea'].polygon(box(2500, 0, 9000, 6500), flat(0.0))

    def promenade_width(s):
        x, z, ux, uz = pose(s, HALF)
        hit = LineString([(x, z), (x + uz * 45.0, z - ux * 45.0)]).intersection(sand_all)
        ds = [math.dist((x, z), c) for g in lines(hit) for c in g.coords]
        return min(ds) if ds else 45.0

    # furniture: stone bollards along the kerb, lamps, planters with a stone rim (no trees yet), benches facing the sea
    for s in np.arange(1.5, LEN, 3.0):
        x, z, _, _ = pose(s, HALF + 0.6)
        shade = rng.uniform(0.74, 0.84)                    # a rounded stone bollard, turned in one piece
        M['stone'].lathe(x, z, [(0.145, BASE), (0.135, BASE + 0.05), (0.135, BASE + 0.31), (0.124, BASE + 0.36), (0.092, BASE + 0.40),
                                (0.045, BASE + 0.42), (0.0, BASE + 0.423)], 12, (shade, shade, shade * 0.98))

    def lamp(s, off, toward, banner=None):
        x, z, ux, uz = pose(s, off)
        ax, az = (uz * toward, -ux * toward)                # the arm reaches over the road
        M['metal'].frustum(x, z, 0.11, 0.07, BASE, BASE + 8.6, 10, cap=False)
        M['metal'].frustum(x, z, 0.16, 0.12, BASE, BASE + 0.9, 10)
        pts = [(x, BASE + 8.5, z), (x + ax * 0.9, BASE + 9.0, z + az * 0.9), (x + ax * 2.3, BASE + 9.15, z + az * 2.3)]
        for (x0, y0, z0), (x1, y1, z1) in zip(pts, pts[1:]):
            M['metal'].quad2((x0, y0 - 0.05, z0), (x1, y1 - 0.05, z1), (x1, y1 + 0.05, z1), (x0, y0 + 0.05, z0), (ux, 0, uz))
            M['metal'].quad2((x0 - ux * 0.05, y0, z0 - uz * 0.05), (x1 - ux * 0.05, y1, z1 - uz * 0.05), (x1 + ux * 0.05, y1, z1 + uz * 0.05), (x0 + ux * 0.05, y0, z0 + uz * 0.05), (0, 1, 0))
        M['metal'].obox(x + ax * 2.6, z + az * 2.6, ax, az, 0.42, 0.14, BASE + 9.07, BASE + 9.17, (0.9, 0.9, 0.9), bottom=True)
        if banner:                                         # a pair of banners on brackets, square to the road (no lettering: no real names)
            for side in (1.0, -1.0):
                def at(b, y):
                    return (x + ax * side * b, BASE + y, z + az * side * b)
                light = tuple(min(1.0, c * 0.5 + 0.5) for c in banner)
                for y0, y1, col in ((3.3, 3.52, banner), (3.52, 3.60, light), (3.60, 3.66, banner), (3.66, 3.80, light), (3.80, 4.72, banner), (4.72, 5.1, (0.93, 0.93, 0.90))):
                    M['fabric'].quad2(at(0.13, y0), at(0.75, y0), at(0.75, y1), at(0.13, y1), (ux, 0.0, uz), col=col)
                for y in (3.28, 5.12):
                    M['metal'].quad2(at(0.0, y - 0.015), at(0.78, y - 0.015), at(0.78, y + 0.015), at(0.0, y + 0.015), (ux, 0.0, uz))
    for k, s in enumerate(np.arange(14.0, LEN, 36.0)):
        lamp(s, HALF + 1.2, -1.0, [(0.10, 0.34, 0.60), (0.86, 0.46, 0.10), (0.10, 0.48, 0.44)][k % 3])
        if not alley_area.buffer(1.5).contains(Point(*pose(s + 18.0, -(HALF + 0.8))[:2])):
            lamp(s + 18.0, -(HALF + 0.8), 1.0)
    ell = affinity.rotate(affinity.scale(Point(0, 0).buffer(1.0, quad_segs=8), 5.2, 1.8), heading, origin=(0, 0), use_radians=True)
    for s in np.arange(26.0, LEN - 10.0, 47.0):
        if promenade_width(s) < 9.0 or s_mark - 75.0 < s < s_mark + 25.0:      # (nothing in front of the name letters)
            continue
        x, z, _, _ = pose(s, HALF + 5.4)
        rim, bed = affinity.translate(ell, x, z), affinity.translate(affinity.scale(ell, 0.9, 0.78), x, z)
        if not promenade.buffer(-0.3).contains(rim):
            continue
        M['granite'].polygon(rim.difference(bed), flat(BASE + 0.42))
        M['stone'].walls(rim, BASE, BASE + 0.42, (0.9, 0.9, 0.88), 1.0)
        M['grass'].polygon(bed, flat(BASE + 0.33))
        _, _, ux, uz = pose(s, 0.0)
        for k, col in zip((-2.4, 0.0, 2.4), rng.sample([(0.85, 0.15, 0.15), (0.1, 0.3, 0.7), (0.95, 0.95, 0.95), (0.95, 0.75, 0.1), (0.1, 0.5, 0.35)], 3)):   # flag poles in the bed
            px, pz = x + ux * k, z + uz * k
            M['painted'].frustum(px, pz, 0.05, 0.035, BASE + 0.33, BASE + 7.6, 8, (0.9, 0.9, 0.9))
            M['fabric'].quad2((px, BASE + 6.6, pz), (px + ux * 1.3, BASE + 6.55, pz + uz * 1.3), (px + ux * 1.3, BASE + 7.4, pz + uz * 1.3), (px, BASE + 7.45, pz), (uz, 0.0, -ux), col=col)

    def bench(x, z, ux, uz):
        for k in range(3):                                 # seat slats, then two back slats on the road side
            M['wood'].obox(x + uz * (k - 1) * 0.15, z - ux * (k - 1) * 0.15, ux, uz, 0.9, 0.065, BASE + 0.40, BASE + 0.44, uvscale=1.0, bottom=True)
        for k in range(2):
            M['wood'].obox(x - uz * 0.27, z + ux * 0.27, ux, uz, 0.9, 0.02, BASE + 0.52 + k * 0.17, BASE + 0.65 + k * 0.17, uvscale=1.0, bottom=True)
        for e in (-0.75, 0.75):
            M['metal'].obox(x + ux * e - uz * 0.03, z + uz * e + ux * 0.03, uz, -ux, 0.27, 0.025, BASE, BASE + 0.40)
            M['metal'].obox(x + ux * e - uz * 0.27, z + uz * e + ux * 0.27, uz, -ux, 0.025, 0.025, BASE + 0.40, BASE + 0.84)
    for s in np.arange(9.0, LEN - 5.0, 23.5):
        w = promenade_width(s)
        if w < 6.0 or s_mark - 18.0 < s < s_mark + 8.0:
            continue
        x, z, ux, uz = pose(s, HALF + w - 1.7)
        if promenade.contains(Point(x, z)):
            bench(x, z, ux, uz)
    for s in np.arange(60.0, LEN - 20.0, 94.0):            # a timber shelter with a bench under it
        w = promenade_width(s)
        if w < 11.0 or s_mark - 75.0 < s < s_mark + 25.0:
            continue
        x, z, ux, uz = pose(s, HALF + w * 0.66)
        if not promenade.buffer(-2.5).contains(Point(x, z)):
            continue
        for a in (-2.3, 2.3):
            for b in (-1.3, 1.3):
                M['wood'].obox(x + ux * a + uz * b, z + uz * a - ux * b, ux, uz, 0.07, 0.07, BASE, BASE + 2.6, (0.75, 0.7, 0.65), 1.0)
        for b in (-1.3, 1.3):
            M['wood'].obox(x + uz * b, z - ux * b, ux, uz, 2.7, 0.06, BASE + 2.6, BASE + 2.76, (0.75, 0.7, 0.65), 1.0, bottom=True)
        for a in np.arange(-2.5, 2.51, 0.45):
            M['wood'].obox(x + ux * a, z + uz * a, uz, -ux, 1.65, 0.035, BASE + 2.76, BASE + 2.84, (0.8, 0.75, 0.7), 1.0, bottom=True)
        bench(x, z, ux, uz)

    def vdisc(mesh, cx, cy, cz, r, nx, nz, cell=None, col=(1, 1, 1)):
        """An upright disc that faces (nx, nz); `cell` = which of the four road signs (u range), None for a plain back."""
        rx, rz = -nz, nx                                   # the viewer's right when looking at its face
        pts, uvs = [], []
        for k in range(21):
            a = 2 * math.pi * k / 20
            pts.append((cx + rx * r * math.cos(a), cy + r * math.sin(a), cz + rz * r * math.cos(a)))
            uvs.append((((cell or 0) + 0.5 + 0.49 * math.cos(a)) / 4.0, 0.5 + 0.49 * math.sin(a)))
        mid, muv = (cx, cy, cz), (((cell or 0) + 0.5) / 4.0, 0.5)
        for k in range(20):
            mesh.quad(mid, pts[k], pts[k + 1], mid, (nx, 0.0, nz), (muv, uvs[k], uvs[k + 1], muv), col)
    for k, s in enumerate(np.arange(start % 85.0 + 30.0, LEN - 10.0, 85.0)):          # signs for the driver, on the sea side, facing back along the road
        x, z, ux, uz = pose(s, HALF + 0.95)
        M['painted'].frustum(x, z, 0.035, 0.035, BASE, BASE + 2.95, 8, (0.72, 0.72, 0.72))
        vdisc(M['roadsigns'], x - ux * 0.045, BASE + 2.6, z - uz * 0.045, 0.3, -ux, -uz, [1, 2, 3, 0][k % 4])
        vdisc(M['painted'], x - ux * 0.04, BASE + 2.6, z - uz * 0.04, 0.3, ux, uz, None, (0.6, 0.6, 0.6))
    for s in np.arange(18.0, LEN, 22.0):                   # gutter grates, both sides
        for off in (HALF - 0.2, -(HALF - 0.2)):
            x, z, ux, uz = pose(s + (7.0 if off < 0 else 0.0), off)
            c = [(x + ux * a + uz * b, ROAD_Y + 0.009, z + uz * a - ux * b) for a, b in ((-0.3, -0.17), (0.3, -0.17), (0.3, 0.17), (-0.3, 0.17))]
            M['grate'].quad(c[0], c[1], c[2], c[3], (0, 1, 0), ((0, 0), (0, 1), (1, 1), (1, 0)))
    # asphalt repairs: patches across a lane and one long trench line, in newer, darker asphalt
    for k in range(9):
        s, off, ln, wd = rng.uniform(10.0, LEN - 20.0), rng.choice([1.6, -1.7, 1.2, -1.3]), rng.uniform(1.5, 6.0), rng.uniform(0.9, 2.4)
        seg = substring(centre, s, s + ln).offset_curve(-off)
        if not seg.is_empty:
            M['asphalt_patch'].polygon(seg.buffer(wd / 2, cap_style='flat').intersection(inner), flat(ROAD_Y + 0.003))
    trench = substring(centre, start + 130.0, start + 215.0).offset_curve(-0.95)
    M['asphalt_patch'].polygon(trench.buffer(0.3, cap_style='flat'), flat(ROAD_Y + 0.003))
    # two zebra crossings over the beach road: red surfacing, white bars, stop lines
    for s in (start + 118.0, start + 318.0):
        zone = substring(centre, s, s + 4.6)
        M['paint_red'].polygon(zone.buffer(HALF - 0.45, cap_style='flat'), flat(ROAD_Y + 0.006))
        bars = [zone.offset_curve(o).buffer(0.22, cap_style='flat') for o in np.arange(-(HALF - 0.85), HALF - 0.84, 0.88)]
        M['paint_white'].polygon(unary_union([b for b in bars if not b.is_empty]), flat(ROAD_Y + 0.012))
        M['paint_white'].polygon(substring(centre, s - 2.6, s - 2.15).buffer(-(HALF - 0.5), single_sided=True), flat(ROAD_Y + 0.009))
        M['paint_white'].polygon(substring(centre, s + 6.75, s + 7.2).buffer(HALF - 0.5, single_sided=True), flat(ROAD_Y + 0.009))

    # what comes with a crossing: a signal on a mast arm beyond it for each approach, a pedestrian head at each kerb, and the
    # diamond painted on the lane ahead of it
    def signal(s, side):
        """side +1: for the lane going up the road (the sea side); -1: for the oncoming lane."""
        x, z, ux, uz = pose(s, side * (HALF + (1.05 if side > 0 else 0.8)))
        ax, az = -uz * side, ux * side                     # across the road, from the pole toward its lane (the driver's left)
        fx, fz = -ux * side, -uz * side                    # the head faces the traffic it is for
        M['metal'].frustum(x, z, 0.10, 0.08, BASE, BASE + 5.9, 10, cap=False)
        M['metal'].frustum(x, z, 0.15, 0.11, BASE, BASE + 0.7, 10)
        y, reach = BASE + 5.6, (1.05 if side > 0 else 0.8) + HALF / 2 + 0.75
        x1, z1 = x + ax * reach, z + az * reach
        M['metal'].quad2((x, y - 0.06, z), (x1, y - 0.04, z1), (x1, y + 0.04, z1), (x, y + 0.06, z), (ux, 0.0, uz))
        M['metal'].quad2((x - ux * 0.05, y, z - uz * 0.05), (x1 - ux * 0.04, y, z1 - uz * 0.04), (x1 + ux * 0.04, y, z1 + uz * 0.04), (x + ux * 0.05, y, z + uz * 0.05), (0, 1, 0))
        hx, hz = x + ax * (reach - 0.75), z + az * (reach - 0.75)                      # the head hangs over the middle of the lane
        M['painted'].obox(hx, hz, ax, az, 0.66, 0.11, y - 0.52, y - 0.08, (0.07, 0.07, 0.08), 1.0, bottom=True)
        for e, col in ((0.42, (0.30, 0.04, 0.04)), (0.0, (0.32, 0.22, 0.04)), (-0.42, (0.15, 1.5, 0.7))):      # red on the driver's left; green lit
            vdisc(M['painted'], hx + ax * e + fx * 0.116, y - 0.30, hz + az * e + fz * 0.116, 0.125, fx, fz, None, col)

    def walk_signal(s, side):
        off = HALF + (1.05 if side > 0 else 0.8)
        x, z, ux, uz = pose(s, side * off)
        fx, fz = -uz * side, ux * side                     # faces across the road
        M['metal'].frustum(x, z, 0.06, 0.05, BASE, BASE + 2.95, 8)
        cx, cz = x + fx * 0.16, z + fz * 0.16
        M['painted'].obox(cx, cz, ux, uz, 0.17, 0.10, BASE + 2.15, BASE + 2.85, (0.07, 0.07, 0.08), 1.0, bottom=True)
        vdisc(M['painted'], cx + fx * 0.106, BASE + 2.67, cz + fz * 0.106, 0.11, fx, fz, None, (1.4, 0.10, 0.08))    # red man lit
        vdisc(M['painted'], cx + fx * 0.106, BASE + 2.34, cz + fz * 0.106, 0.11, fx, fz, None, (0.03, 0.20, 0.10))

    diamond = Polygon([(-2.5, 0.0), (0.0, 0.75), (2.5, 0.0), (0.0, -0.75)])
    diamond = diamond.difference(diamond.buffer(-0.2, join_style='mitre'))
    for s in (start + 118.0, start + 318.0):
        signal(s + 5.9, 1.0)
        signal(s - 1.3, -1.0)
        walk_signal(s + 2.3, 1.0)
        walk_signal(s + 2.3, -1.0)
        for d, off in ((-34.0, HALF / 2 - 0.1), (-54.0, HALF / 2 - 0.1), (38.6, -(HALF / 2 - 0.1)), (58.6, -(HALF / 2 - 0.1))):
            if 5.0 < s + d < LEN - 5.0:
                x, z, ux, uz = pose(s + d, off)
                M['paint_white'].polygon(affinity.translate(affinity.rotate(diamond, math.atan2(uz, ux), origin=(0, 0), use_radians=True), x, z), flat(ROAD_Y + 0.008))
    # cabinets (traffic control, telecom) on the town-side sidewalk
    for s in (start + 112.0, start + 236.0, start + 392.0):
        x, z, ux, uz = pose(s, -(HALF + 0.75))
        if sidewalk.contains(Point(x, z)):
            M['painted'].obox(x, z, ux, uz, 0.36, 0.22, BASE, BASE + 1.3, rng.choice([(0.42, 0.47, 0.44), (0.6, 0.6, 0.58), (0.35, 0.38, 0.42)]), 1.0)
            M['stone'].obox(x, z, ux, uz, 0.42, 0.28, BASE, BASE + 0.08, (0.8, 0.8, 0.8), 1.0)

    # ---- the landmark: "안녕, 광안리" as on the real beach (the user's photo and correction, 2026-11-11): bold square-cut
    # letters in red, standing on the sand, parallel to the road and facing it, enlarged so they are seen from the driver's seat.
    # Letter shapes: Noto Sans KR Bold (OFL), made a little heavier and otherwise left as printed. A printed syllable standing
    # free has strokes that would hang in the air, so every loose part gets a thin strut straight down (it ends in the part
    # below it, or in the base). Joining the parts instead was tried: the top of 광 closed up into something like ㅍ.
    # The faces are self-lit a little (the real letters are lit): they look away from the sun here.
    # Tried before and dropped: white Latin letters (lost against the skyline), free-standing blue Hangul (strokes in the air),
    # white-on-blue slabs (a name plate), rounded handwriting turned toward the driver (not what stands there).
    FONT = FontProperties(fname='C:/Windows/Fonts/NotoSansKR-Bold.ttf')

    def glyph(text):
        """`text` as polygons in font units (size 100): x along the line, y up from the baseline."""
        shape = Polygon()
        for ring in sorted((Polygon(r).buffer(0) for r in TextPath((0, 0), text, size=100, prop=FONT).to_polygons() if len(r) >= 4), key=lambda g: -g.area):
            shape = shape.symmetric_difference(ring)       # even-odd: a ring inside another is a hole
        return shape

    TALL, DEPTH, HEAVY, STRUT, TRACK = 5.0, 0.6, 0.008, 0.16, 0.10
    ref = glyph('안녕광안리')
    k = TALL / (ref.bounds[3] - ref.bounds[1])
    foot = ref.bounds[1] * k
    parts, x, legs, loose = [], 0.0, 0, []
    for ch in '안녕, 광안리':
        if ch == ' ':
            x += 0.28 * TALL
            continue
        g = affinity.scale(glyph(ch), k, k, origin=(0, 0))
        g = affinity.translate(g, x - g.bounds[0], -foot).buffer(HEAVY * TALL, join_style='mitre')
        if ch != ',':
            for piece in polys(g):
                if piece.bounds[1] > 0.15:                 # still in the air: a leg from its lowest part down to the base
                    low = piece.intersection(box(-1e4, piece.bounds[1], 1e4, piece.bounds[1] + 0.12))
                    cx = low.centroid.x
                    g = g.union(box(cx - STRUT / 2, 0.0, cx + STRUT / 2, piece.bounds[1] + 0.12))
                    legs += 1
            loose.append(len(polys(g)))
        parts.append(g.intersection(box(-1e4, -0.5, 1e4, 1e4)))
        x = g.bounds[2] + TRACK * TALL
    word = unary_union(parts).simplify(0.01)
    word = affinity.translate(word, -word.bounds[0], 0.0)
    total = word.bounds[2]

    cx0, cz0, ux, uz = pose(s_mark, HALF + promenade_width(s_mark) + 7.0)      # on the sand, 7 m past the promenade's edge
    front = (cx0 + ux * total / 2, cz0 + uz * total / 2, -ux, -uz, -uz, ux)    # read from the road: origin, the reader's right, the face normal
    back = (cx0 - ux * total / 2, cz0 - uz * total / 2, ux, uz, uz, -ux)       # the same thing seen from the water

    def stand(basis, shape, t0, y0, d0, depth, front_col, side_col):
        """An upright shape: t along the word, y up, d toward the reader; its face at d0, extruded `depth` back."""
        ox, oz, rx, rz, nx, nz = basis

        def at(t, y, d):
            return (ox + rx * (t0 + t) + nx * d, y0 + y, oz + rz * (t0 + t) + nz * d)
        mesh = M['landmark']
        for g in polys(shape):
            g = orient(g, 1.0)
            rings = [list(g.exterior.coords)[:-1]] + [list(h.coords)[:-1] for h in g.interiors]
            pts, ends = [], []
            for r in rings:
                pts += r
                ends.append(len(pts))
            arr = np.array(pts, dtype=np.float64)
            idx = mapbox_earcut.triangulate_float64(arr, np.array(ends, dtype=np.uint32))
            i0 = mesh._add([at(q[0], q[1], d0) for q in arr], [(q[0] / 2.0, q[1] / 2.0) for q in arr], front_col)
            for j in range(0, len(idx), 3):
                a, b, c = int(idx[j]), int(idx[j + 1]), int(idx[j + 2])
                pa, pb, pc = at(arr[a][0], arr[a][1], d0), at(arr[b][0], arr[b][1], d0), at(arr[c][0], arr[c][1], d0)
                e1, e2 = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]), (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
                cross = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                if cross[0] * nx + cross[2] * nz < 0:      # Unity front faces: cross(b - a, c - a) points at the viewer
                    b, c = c, b
                mesh.t += [i0 + a, i0 + b, i0 + c]
            for edge in ([g.exterior] + list(g.interiors) if depth > 0 else []):   # the sides
                c = list(edge.coords)
                for (ax, ay), (bx, by) in zip(c, c[1:]):
                    L = math.hypot(bx - ax, by - ay)
                    if L < 1e-4:
                        continue
                    ox2, oy2 = (by - ay) / L, -(bx - ax) / L                   # out of the shape
                    mesh.quad(at(ax, ay, d0 - depth), at(bx, by, d0 - depth), at(bx, by, d0), at(ax, ay, d0), (rx * ox2, oy2, rz * ox2), col=side_col)

    foot_top = SAND_TOP + 0.15
    red, red_side = (0.90, 0.10, 0.06), (0.62, 0.05, 0.04)
    stand(front, word, 0.0, foot_top - 0.03, DEPTH / 2, DEPTH, red, red_side)
    stand(back, affinity.translate(affinity.scale(word, -1.0, 1.0, origin=(0, 0)), total, 0.0), 0.0, foot_top - 0.03, DEPTH / 2, 0.0, red, red_side)
    M['stone'].obox(cx0, cz0, ux, uz, total / 2 + 0.6, DEPTH / 2 + 0.45, 0.0, foot_top, (0.72, 0.72, 0.70), 1.5)
    ends = [Point(cx0 + ux * e, cz0 + uz * e) for e in (-total / 2, total / 2)]
    print('landmark: %.1f m long, %.1f m tall, %.0f m from the road centre, %.0f-%.0f m from the water, on the sand: %s; pieces per syllable %s, legs %d'
          % (total, word.bounds[3], centre.distance(Point(cx0, cz0)), min(e.distance(water) for e in ends), max(e.distance(water) for e in ends),
             all(sand_all.contains(e) for e in ends), loose, legs))

    # ---- buildings: modelled beside the road, boxes with a window texture farther away, on the real footprints
    T = json.loads((DATA / 'BusanTerrain.json').read_text())
    tc, tr = T['columns'], T['rows']
    TX = np.array([v['x'] for v in T['vertices']]).reshape(tr, tc)
    TY = np.array([v['y'] for v in T['vertices']]).reshape(tr, tc)
    TZ = np.array([v['z'] for v in T['vertices']]).reshape(tr, tc)

    def dem(x, z):
        fx, fz = (x - TX[0, 0]) / (TX[0, 1] - TX[0, 0]), (z - TZ[0, 0]) / (TZ[1, 0] - TZ[0, 0])
        c, r = int(min(max(fx, 0), tc - 2)), int(min(max(fz, 0), tr - 2))
        tx, tz = fx - c, fz - r
        return (TY[r, c] * (1 - tx) + TY[r, c + 1] * tx) * (1 - tz) + (TY[r + 1, c] * (1 - tx) + TY[r + 1, c + 1] * tx) * tz
    buildings = json.loads((CONCEPTS / 'busan-slice-buildings-osm.json').read_text(encoding='utf-8'))['elements']
    modelled = boxes = 0
    for e in buildings:
        if len(e.get('geometry', [])) < 3:
            continue
        p = Polygon([proj(q['lat'], q['lon']) for q in e['geometry']]).buffer(0)
        if p.is_empty or p.geom_type != 'Polygon' or p.intersects(road_main) or p.intersects(alley_area.buffer(-0.5)):
            continue
        town = land_side.contains(p.centroid)
        if not town and (p.area < 60.0 or sea_side.contains(p.centroid)):
            continue
        lv = e.get('tags', {}).get('building:levels')
        try:
            storeys = float(lv) if lv else None
        except ValueError:
            storeys = None
        if storeys is None:
            storeys = 3 if p.area < 150 else 5 if p.area < 400 else 7
        d = p.distance(centre)
        if town and d < 48.0 and p.area > 12.0:
            building(M, p, storeys, rng, centre, d < 24.0)
            modelled += 1
        else:
            y0 = max(BASE - 0.1, dem(p.centroid.x, p.centroid.y) - 5.0)
            top = y0 + storeys * FLOOR
            shade = rng.uniform(0.7, 1.0)
            col = (shade, shade * rng.uniform(0.95, 1.0), shade * rng.uniform(0.9, 1.0))
            M['windows'].walls(p.simplify(1.0), y0 - 6.0, top, col, 13.2)       # one tile = 4 windows by 4 storeys
            M['roof'].polygon(p, flat(top), (0.7, 0.7, 0.69))
            boxes += 1

    # ---- the far shore: flat land from the drive map's ground grid, hills from the terrain grid, the bridge
    G = json.loads((DATA / 'BusanSliceGround.json').read_text(encoding='utf-8'))
    cls = np.array(G['c']).reshape(G['rows'], G['cols'])
    rr, cc = np.nonzero(cls != 1)
    st = G['step']
    land_all = shapely.union_all(shapely.box(G['x0'] + cc * st - st / 2, G['z0'] + rr * st - st / 2, G['x0'] + cc * st + st / 2, G['z0'] + rr * st + st / 2))
    far_land = land_all.simplify(10.0).difference(sea_side).difference(road_main.buffer(1.0)).difference(land_side)
    M['yard'].polygon(far_land, flat(BASE - 0.07))
    M['stone'].walls(far_land, 0.0, BASE - 0.07, (0.7, 0.7, 0.69), 3.0)
    hills = 0
    for r in range(tr - 1):
        for c in range(tc - 1):
            x0, z0 = TX[r, c], TZ[r, c]
            if not (1000 < x0 < 11000 and -2500 < z0 < 9500):
                continue
            hs = [TY[r, c], TY[r, c + 1], TY[r + 1, c + 1], TY[r + 1, c]]
            if max(hs) < 30.0 or Point(x0, z0).distance(centre) < 700.0:
                continue
            p = [(TX[r, c], hs[0] - 6.0, TZ[r, c]), (TX[r, c + 1], hs[1] - 6.0, TZ[r, c + 1]), (TX[r + 1, c + 1], hs[2] - 6.0, TZ[r + 1, c + 1]), (TX[r + 1, c], hs[3] - 6.0, TZ[r + 1, c])]
            M['hill'].quad(p[0], p[1], p[2], p[3], (0, 1, 0))
            hills += 1
    route = json.loads((DATA / 'BusanSliceRoute.json').read_text(encoding='utf-8'))
    deck = LineString([(p['x'], p['z']) for p in route['points'] if p['k'] == 2])
    towers = [(t['x'], t['z']) for t in route['towers']]
    span = sorted(deck.project(Point(t)) for t in towers)
    for s in np.arange(0.0, deck.length - 30.0, 30.0):
        p, q = deck.interpolate(s), deck.interpolate(s + 30.0)
        M['bridge'].obox((p.x + q.x) / 2, (p.y + q.y) / 2, (q.x - p.x) / 30.0, (q.y - p.y) / 30.0, 15.2, DECK_W / 2, DECK_Y - DECK_DEPTH, DECK_Y, (0.9, 0.9, 0.9), 10.0, bottom=True)
    for s in np.arange(0.0, deck.length, 60.0):
        if span[0] - 200.0 < s < span[1] + 200.0:
            continue
        p, q = deck.interpolate(s), deck.interpolate(min(deck.length, s + 1.0))
        M['bridge'].obox(p.x, p.y, q.x - p.x, q.y - p.y, 2.0, 8.0, 0.0, DECK_Y - DECK_DEPTH, (0.85, 0.85, 0.85), 10.0)
    for s in span:
        p, q = deck.interpolate(s), deck.interpolate(s + 1.0)
        ux, uz = q.x - p.x, q.y - p.y
        for side in (-1, 1):
            M['bridge'].obox(p.x - uz * side * 14.0, p.y + ux * side * 14.0, ux, uz, 2.5, 2.0, 0.0, TOWER_Y, (1, 1, 1), 10.0)
        for y in (58.0, 98.0):
            M['bridge'].obox(p.x, p.y, ux, uz, 2.0, 14.0, y, y + 4.0, (1, 1, 1), 10.0)

    def cable(s0, y0, s1, y1, sag):
        """A main cable between two points of the deck line, on both edges of the deck."""
        n = 24
        pts = []
        for k in range(n + 1):
            t = k / n
            p, q = deck.interpolate(s0 + (s1 - s0) * t), deck.interpolate(min(deck.length, s0 + (s1 - s0) * t + 1.0))
            pts.append((p.x, p.y, q.x - p.x, q.y - p.y, y0 + (y1 - y0) * t - sag * 4.0 * t * (1.0 - t)))
        for (xa, za, ux, uz, ya), (xb, zb, _, _, yb) in zip(pts, pts[1:]):
            for side in (-12.0, 12.0):
                ox, oz = -uz * side, ux * side
                M['bridge'].quad2((xa + ox, ya - 0.6, za + oz), (xb + ox, yb - 0.6, zb + oz), (xb + ox, yb + 0.6, zb + oz), (xa + ox, ya + 0.6, za + oz), (-uz, 0, ux), col=(0.95, 0.95, 0.95))
    cable(span[0], TOWER_Y - 2.0, span[1], TOWER_Y - 2.0, TOWER_Y - DECK_Y - 8.0)
    cable(span[0] - 200.0, DECK_Y + 1.0, span[0], TOWER_Y - 2.0, 6.0)
    cable(span[1], TOWER_Y - 2.0, span[1] + 200.0, DECK_Y + 1.0, 6.0)

    # ---- cars standing in the road (the project's own Hyundai models), as on the real street
    veh = 'Assets/ParkingLotEnvironment/CloudPilot/ParkingContext20261105/ReusableVehicles/'
    cars = []
    for s, off, back, name in ((start + 78, -1.75, True, 'Hyundai_Tucson_White'), (start + 86.5, -1.75, True, 'Hyundai_Azera_Silver'), (start + 95, -1.7, True, 'Hyundai_i30_Blue'),
                               (start + 205, -1.75, True, 'Hyundai_Tucson_Graphite'), (start + 250, 1.75, False, 'Hyundai_Azera_Navy'), (start + 330, 1.75, False, 'Hyundai_i30_Black'),
                               (start + 345, -1.75, True, 'Hyundai_Tucson_Black'), (start + 440, 1.7, False, 'Hyundai_Porter_II_Blue'),
                               (start + 62, 1.75, False, 'Hyundai_Azera_Silver'), (start + 128.5, -1.75, True, 'Hyundai_i30_Burgundy'), (start + 136.5, -1.7, True, 'Hyundai_Tucson_Black'),
                               (start + 192, 1.8, False, 'Generic_DeliveryTruck'), (start + 300, -1.75, True, 'Hyundai_Azera_Navy'), (start + 388, 1.75, False, 'Hyundai_Tucson_White'),
                               (start + 412, -1.75, True, 'Hyundai_i30_Burgundy'), (start + 470, -1.7, True, 'Hyundai_Tucson_Graphite')):
        x, z, ux, uz = pose(s, off)
        cars.append({'prefab': veh + name + '.prefab', 'x': round(x, 2), 'y': ROAD_Y, 'z': round(z, 2), 'yaw': round(math.degrees(math.atan2(ux, uz)) + (180.0 if back else 0.0), 1)})

    # ---- camera views: the driver's eye in the lane on the sea side (the game camera's 62 degrees)
    views = []

    def look(name, s, turn, dist=40.0, y=1.2, off=HALF / 2, fov=62):
        x, z, ux, uz = pose(s, off)
        c, k = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        rx, rz = ux * c + uz * k, uz * c - ux * k         # turn > 0: to the right
        views.append({'name': name, 'px': x, 'py': ROAD_Y + y, 'pz': z, 'tx': x + rx * dist, 'ty': ROAD_Y + y - 0.25, 'tz': z + rz * dist, 'fov': fov})
    for d in (40, 100, 160, 280, 400):
        look('D%03d_driver' % d, start + d, 0.0)
    look('L160_glance_left', start + 160, -38.0)
    look('L290_glance_left', start + 290, -55.0)
    look('G280_glance_right', start + 280, 50.0)
    look('K120_kerb_close', start + 120, 24.0, 12.0, 1.2)
    look('M130_landmark', start + 130, 10.0)
    look('M200_landmark_near', start + 200, 22.0)
    look('M235_landmark_beside', start + 235, 60.0)
    look('M257_landmark_front', start + 257, 100.0)
    x, z, ux, uz = pose(start + 250, -70.0)
    views.append({'name': 'T250_from_above', 'px': x - ux * 120, 'py': 90.0, 'pz': z - uz * 120, 'tx': x + ux * 120 + uz * 110, 'ty': 0.0, 'tz': z + uz * 120 - ux * 110, 'fov': 55})

    out = {'note': 'Generated by tools/build-gwangalli-blockout.py. Map data from OpenStreetMap contributors (ODbL).',
           'heading': heading, 'sunYaw': 0.0, 'sunPitch': 38.0,
           'probe': [round(v, 2) for v in (pose(start + 200, 0.0)[0], ROAD_Y + 2.0, pose(start + 200, 0.0)[1])],
           'meshes': [dict(MAT[k], name=k, v=m.v, uv=m.uv, c=m.c, t=m.t) for k, m in M.items() if m.t],
           'cars': cars, 'views': views}
    OUT.write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
    print('road %.0f m (the 500 m start at %.0f), side-street area %.0f m2, promenade %.0f m2, sand %.0f m2' % (LEN, start, alley_area.area, promenade.area, sand.area))
    print('buildings modelled %d, boxes %d, hill cells %d, cars %d' % (modelled, boxes, hills, len(cars)))
    tri = {k: len(m.t) // 3 for k, m in M.items() if m.t}
    print('triangles', sum(tri.values()), dict(sorted(tri.items(), key=lambda kv: -kv[1])[:8]), 'MB %.1f' % (OUT.stat().st_size / 1048576))


if __name__ == '__main__':
    main()
