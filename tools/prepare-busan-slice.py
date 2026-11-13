"""Prepare the Busan drive slice (Marine City -> Gwangan Bridge -> Gwangalli) for Unity.

Outputs under unity/InputProbe/Assets/BusanEnvironment/Editor/Data:
  BusanSliceRoute.json     course polyline (kind/width per point), towers, jump points
  BusanSliceNetwork.json   side-street ribbons, junctions, course mouths and road closures within 550 m of the course (alleys included)
  BusanSliceGround.json    20 m height/class grid (land, sea, beach, park, forest)
  BusanSliceBuildings.json real footprints plus course-side infill parcels
Also writes a plan-view PNG for checking placement without Unity.

All elevations are design values (DEM + offset, bridge draft heights), not survey data.
Source geometry is OpenStreetMap (ODbL). Run: py -3 tools/prepare-busan-slice.py
"""
import collections
import heapq
import io
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MplPath
from scipy import sparse
from scipy.ndimage import map_coordinates
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from busan_reference_sources import load_reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data'
CONCEPTS = ROOT / 'docs/concepts'
PLAN_PNG = CONCEPTS / 'busan-slice-v2-plan-view.png'

ORIGIN_LON, ORIGIN_LAT, RADIUS = 129.06, 35.12, 6371000.0
START_XZ = (7399.0, 4076.0)
SPAN_WAY = 580959059
BEACH_WAYS = [474161216, 474161219, 474161217, 37399344, 801453631, 795710147,
              801455980, 801455981, 801455982, 165503746, 165503748]
RESAMPLE = 15.0
NET_RESAMPLE = 18.0
MAX_GRADE = 0.07
SMOOTH_WINDOW = 9
NEAR = 520.0
GRID = 20.0
GROUND_MARGIN = 700.0
ROAD_OFFSET = 3.0           # road surface above DEM
GROUND_OFFSET = 2.75        # ground = road - 0.25
SEA_LEVEL = 0.0
ELEVATED = 8.0
FLAT_EDGE = 29.0            # ground matches the road this far beyond the road edge
BLEND = 30.0
ALLEY_FLAT_EDGE = 12.0   # alleys flatten the ground much less than arteries
ALLEY_BLEND = 14.0
INFILL_SIDE_RANGE = 400.0
INFILL_SIDE_MAX = 700
KIND = {'city': 0, 'approach': 1, 'bridge': 2, 'beach': 3}
CLASS_IDS = {'urban': 0, 'sea': 1, 'beach': 2, 'park': 3, 'forest': 4}
HIGHWAY_CLASS = {'primary': 0, 'secondary': 1, 'tertiary': 2, 'residential': 3, 'living_street': 4,
                 'unclassified': 3, 'secondary_link': 5, 'tertiary_link': 5, 'primary_link': 5}
DEFAULT_WIDTH = {'primary': 16, 'secondary': 14, 'tertiary': 10, 'residential': 7,
                 'living_street': 5, 'unclassified': 7, 'service': 5}

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def project(lon, lat):
    return (RADIUS * math.radians(lon - ORIGIN_LON) * math.cos(math.radians(ORIGIN_LAT)),
            RADIUS * math.radians(lat - ORIGIN_LAT))


def proj_g(g):
    return project(g['lon'], g['lat'])


PENDING = {}


def stage(path, text):
    """Collect an output; commit() writes every file to a temp name first and replaces them together, so a failed run never leaves half-new data."""
    PENDING[path] = text


def commit():
    for path, text in PENDING.items():
        path.with_suffix(path.suffix + '.tmp').write_text(text, encoding='utf-8')
    for path in PENDING:
        path.with_suffix(path.suffix + '.tmp').replace(path)


def log(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------- inputs

def load_inputs():
    streets = json.loads((CONCEPTS / 'busan-slice-streets-osm.json').read_text(encoding='utf-8'))
    ways = {w['id']: w for w in streets['elements']}
    pos = {}
    for w in streets['elements']:
        for n, g in zip(w['nodes'], w['geometry']):
            pos[n] = proj_g(g)
    buildings = json.loads((CONCEPTS / 'busan-slice-buildings-osm.json').read_text(encoding='utf-8'))
    landcover = json.loads((CONCEPTS / 'busan-slice-landcover-osm.json').read_text(encoding='utf-8'))
    terrain = json.loads((DATA / 'BusanTerrain.json').read_text())
    draft = json.loads((DATA / 'BusanBridgeDraft.json').read_text())
    geo = load_reference()
    return streets, ways, pos, buildings, landcover, terrain, draft, geo


class Dem:
    def __init__(self, terrain):
        cols, rows = terrain['columns'], terrain['rows']
        v = terrain['vertices']
        self.x0, self.z0 = v[0]['x'], v[0]['z']
        self.dx, self.dz = v[1]['x'] - self.x0, v[cols]['z'] - self.z0
        self.h = np.array([p['y'] for p in v], dtype=np.float64).reshape(rows, cols)

    def __call__(self, x, z):
        scalar = np.ndim(x) == 0
        gx = (np.atleast_1d(np.asarray(x, dtype=np.float64)) - self.x0) / self.dx
        gz = (np.atleast_1d(np.asarray(z, dtype=np.float64)) - self.z0) / self.dz
        out = map_coordinates(self.h, [gz, gx], order=1, mode='nearest')
        return float(out[0]) if scalar else out


# --------------------------------------------------------------------------- course

def build_course_edges(ways, pos):
    graph = collections.defaultdict(list)
    for w in ways.values():
        t = w['tags']
        if t.get('highway') == 'service':
            continue
        ow = t.get('oneway')
        for a, b in zip(w['nodes'], w['nodes'][1:]):
            if a == b:
                continue
            length = math.dist(pos[a], pos[b])
            if ow != '-1':
                graph[a].append((b, length, w['id']))
            if ow not in ('yes', '1', 'true'):
                graph[b].append((a, length, w['id']))

    def path(start, end):
        queue = [(0.0, start)]
        dist = {start: 0.0}
        prev = {}
        while queue:
            c, a = heapq.heappop(queue)
            if c != dist[a]:
                continue
            if a == end:
                seq, n = [], a
                while n != start:
                    p, way = prev[n]
                    seq.append((p, n, way))
                    n = p
                return list(reversed(seq))
            for b, l, way in graph[a]:
                if c + l < dist.get(b, 1e18):
                    dist[b] = c + l
                    prev[b] = (a, way)
                    heapq.heappush(queue, (c + l, b))
        raise ValueError('no path')

    marine = [n for w in ways.values() if w['tags'].get('name') == '마린시티1로' for n in w['nodes']]
    start = min(marine, key=lambda n: math.dist(pos[n], START_XZ))
    span = ways[SPAN_WAY]
    edges = path(start, span['nodes'][0])
    edges += [(a, b, SPAN_WAY) for a, b in zip(span['nodes'], span['nodes'][1:])]
    first_beach = ways[BEACH_WAYS[0]]['nodes'][0]
    edges += path(span['nodes'][-1], first_beach)
    for wid in BEACH_WAYS:
        nodes = ways[wid]['nodes']
        edges += [(a, b, wid) for a, b in zip(nodes, nodes[1:])]
    # the ramp reaches the beach road 59 m before its south end; the listed beach ways start at that
    # end, so the course would run out and straight back over the same segment (a zero-width fold).
    collapsed = True
    while collapsed:
        collapsed = False
        for i in range(len(edges) - 1):
            if edges[i][0] == edges[i + 1][1] and edges[i][1] == edges[i + 1][0]:
                del edges[i:i + 2]
                collapsed = True
                break
    for (a, b, _), (c, d, _) in zip(edges, edges[1:]):
        if b != c:
            raise ValueError(f'course broken between {b} and {c}')
    return edges


def way_attr(way):
    t = way['tags']
    hw = t.get('highway', '')
    bridge = t.get('bridge') not in (None, 'no')
    lanes = int(t['lanes']) if t.get('lanes', '').isdigit() else 0
    oneway = t.get('oneway') in ('yes', '1', 'true')
    if t.get('name') == '광안해변로':
        kind, width = 'beach', 10.0
    elif hw == 'trunk' and (bridge or t.get('name') == '광안대로'):
        kind, width = 'bridge', 18.0
    elif hw in ('trunk_link', 'secondary_link', 'tertiary_link', 'primary_link'):
        kind, width = 'approach', 8.0
    else:
        kind = 'city'
        width = lanes * 3.5 + 1.0 if lanes else DEFAULT_WIDTH.get(hw, 12)
        width = max(9.0, min(width, 16.0))
    return kind, width, lanes, oneway, bridge


def polyline_len(p):
    return sum(math.dist(a, b) for a, b in zip(p, p[1:]))


def fillet_polyline(pts, pinned, halfw, h=None, min_radius=0.0):
    """Round sharp interior vertices (pts: list of (x,z), h: heights) so ribbons do not fold."""
    out = [pts[0]]
    outh = [h[0]] if h is not None else None
    n = len(pts)
    for i in range(1, n - 1):
        p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
        a = (p1[0] - p0[0], p1[1] - p0[1])
        b = (p2[0] - p1[0], p2[1] - p1[1])
        la, lb = math.hypot(*a), math.hypot(*b)
        if la < 1e-6 or lb < 1e-6:
            continue
        cosang = (a[0] * b[0] + a[1] * b[1]) / (la * lb)
        turn = math.acos(max(-1.0, min(1.0, cosang)))
        if turn < math.radians(14) or pinned[i] or turn > math.radians(170):
            out.append(p1)
            if outh is not None:
                outh.append(h[i])
            continue
        radius = max(2.0 * halfw[i], 14.0)
        t = radius * math.tan(turn / 2)
        cap = 0.45 * min(la, lb)
        if t > cap:
            t = cap
            radius = t / math.tan(turn / 2)
        if radius < min_radius:           # the ribbon cannot follow this arc: keep the vertex, fillet_safe removes any fold
            out.append(p1)
            if outh is not None:
                outh.append(h[i])
            continue
        ta = (p1[0] - a[0] / la * t, p1[1] - a[1] / la * t)
        tb = (p1[0] + b[0] / lb * t, p1[1] + b[1] / lb * t)
        cross = a[0] * b[1] - a[1] * b[0]
        side = 1.0 if cross > 0 else -1.0       # left turn when cross > 0 (x east, z north)
        nrm = (-a[1] / la * side, a[0] / la * side)
        center = (ta[0] + nrm[0] * radius, ta[1] + nrm[1] * radius)
        a0 = math.atan2(ta[1] - center[1], ta[0] - center[0])
        a1 = math.atan2(tb[1] - center[1], tb[0] - center[0])
        da = a1 - a0
        while da > math.pi:
            da -= 2 * math.pi
        while da < -math.pi:
            da += 2 * math.pi
        steps = max(2, int(abs(da) / math.radians(12)) + 1)
        ha = hb = None
        if h is not None:
            ha = h[i] + (h[i - 1] - h[i]) * (t / la)
            hb = h[i] + (h[i + 1] - h[i]) * (t / lb)
        for k in range(steps + 1):
            ang = a0 + da * k / steps
            out.append((center[0] + radius * math.cos(ang), center[1] + radius * math.sin(ang)))
            if outh is not None:
                outh.append(ha + (hb - ha) * k / steps)
    out.append(pts[-1])
    if outh is not None:
        outh.append(h[-1])
    return (out, outh) if h is not None else out


def densify(pts, hs, spacing, keep=None):
    """Insert points so no gap exceeds spacing. keep: parallel list of payloads propagated to vertices."""
    op, oh, ok = [pts[0]], [hs[0]], [keep[0] if keep else None]
    for i in range(1, len(pts)):
        d = math.dist(pts[i - 1], pts[i])
        k = max(1, int(math.ceil(d / spacing)))
        for j in range(1, k + 1):
            t = j / k
            op.append((pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * t, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * t))
            oh.append(hs[i - 1] + (hs[i] - hs[i - 1]) * t)
            ok.append((keep[i] if keep else None) if j == k else None)
    return op, oh, ok


# --------------------------------------------------------------------------- road network (v3)
# Order: building clearance -> way selection and class 6 filter -> chains -> course contact (clip, parallel
# drop, synthetic ends) -> leaf extension -> pruning with closures -> components -> heights -> ribbons.

ALLEY_SKIP = {'parking_aisle', 'driveway', 'drive-through', 'emergency_access'}
SKIP_TYPES = {'roof', 'shed', 'garage', 'garages', 'carport', 'hut', 'cabin', 'service', 'greenhouse', 'container',
              'kiosk', 'construction', 'ruins', 'toilets', 'transformer_tower', 'bunker'}
R_KEEP = 550.0              # roads are kept this far from the course (33 m inside the OSM cache edge)
ALLEY_MIN_CLEARANCE = 2.2
DEAD_END_MIN = 12.0
CLOSURE_KEEP = 40.0
EXTEND_MAX = 35.0
PARALLEL_FRACTION = 0.5
PARALLEL_MIN_LEN = 30.0
FLARE_LEN = 8.0
FLARE_WIDTH = 7.0


def road_class(t):
    hw = t.get('highway')
    if hw == 'service':
        return None if t.get('service') in ALLEY_SKIP else 6
    if hw == 'trunk_link':
        if t.get('toll') == 'yes' or any(t.get(k) not in (None, 'no') for k in ('layer', 'bridge', 'tunnel')):
            return None
        return 5
    return HIGHWAY_CLASS.get(hw)


def usable_way(w):
    t = w['tags']
    cls = road_class(t)
    if cls is None or t.get('tunnel') not in (None, 'no'):
        return None
    if t['highway'].endswith('_link') and t.get('bridge') not in (None, 'no'):
        return None
    return cls


def base_width(t):
    hw = t['highway']
    lanes = int(t['lanes']) if t.get('lanes', '').isdigit() else 0
    if lanes:
        width = lanes * 3.4 + 1.0
    elif hw.endswith('_link'):
        width = 7.0
    else:
        width = DEFAULT_WIDTH.get(hw, 7.0)
        # The defaults describe a two-way road. A one-way carriageway of a divided road (Haeun-daero 394beon-gil, ~25 m between the
        # twins) with the full 14 m overlapped its twin and the cross links: that was the jagged layered outline in the top view.
        if t.get('oneway') in ('yes', '1', 'true'):
            width = max(min(width, 6.0), width * 0.55)
    return max(4.0, min(width, 16.0)), lanes


class CourseGeom:
    """Course resampled at 1 m with the same index mapping as tools/check-busan-network.py."""

    def __init__(self, xs, zs, cum, ys, p_width, elevated):
        self.s = np.arange(0.0, float(cum[-1]), 1.0)
        self.xy = np.column_stack([np.interp(self.s, cum, xs), np.interp(self.s, cum, zs)])
        self.y = np.interp(self.s, cum, ys)
        self.idx = np.clip(np.searchsorted(cum, self.s), 0, len(xs) - 1)
        self.half = np.asarray(p_width)[self.idx] / 2
        self.elev = np.asarray(elevated)[self.idx].astype(bool)
        self.tree = cKDTree(self.xy)

    def depth(self, pts):
        """Positive when a point lies inside the ribbon of a ground-level course stretch."""
        d, fi = self.tree.query(pts)
        return np.where(self.elev[fi], -1.0, self.half[fi] - 0.5 - d), d, fi


class Clearance:
    """Exact distance from a point to the nearest building wall (0 inside a footprint)."""

    def __init__(self, buildings_raw):
        self.rings = []
        samples = []
        for el in buildings_raw['elements']:
            t = el.get('tags', {})
            if t.get('building', 'yes') in SKIP_TYPES:
                continue
            ring = [proj_g(g) for g in el['geometry']]
            if ring[0] == ring[-1]:
                ring = ring[:-1]
            if len(ring) < 3:
                continue
            if abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2 < 25:
                continue
            self.rings.append(np.array(ring))
            closed = ring + ring[:1]
            for a, b in zip(closed, closed[1:]):
                m = max(1, int(math.ceil(math.dist(a, b) / 0.5)))
                tt = np.arange(m) / m
                samples.append(np.column_stack([a[0] + (b[0] - a[0]) * tt, a[1] + (b[1] - a[1]) * tt]))
        self.tree = cKDTree(np.vstack(samples))
        self.lo = np.array([r.min(0) for r in self.rings])
        self.hi = np.array([r.max(0) for r in self.rings])

    def __call__(self, pts):
        pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        out = self.tree.query(pts)[0]
        near = np.where((self.lo[:, 0] <= pts[:, 0].max()) & (self.hi[:, 0] >= pts[:, 0].min()) &
                        (self.lo[:, 1] <= pts[:, 1].max()) & (self.hi[:, 1] >= pts[:, 1].min()))[0]
        if len(near) == 0:
            return out
        ptree = cKDTree(pts)
        for k in near:
            lo, hi = self.lo[k], self.hi[k]
            hit = ptree.query_ball_point((lo + hi) / 2, float(np.hypot(*(hi - lo)) / 2) + 0.1)
            if hit:
                hit = np.array(hit)
                inside = MplPath(self.rings[k]).contains_points(pts[hit])
                out[hit[inside]] = 0.0
        return out


def poly_cum(pts):
    c = [0.0]
    for a, b in zip(pts, pts[1:]):
        c.append(c[-1] + math.dist(a, b))
    return c


def point_at(pts, cum, s):
    s = min(max(s, 0.0), cum[-1])
    lo, hi = 0, len(cum) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if cum[mid] <= s:
            lo = mid
        else:
            hi = mid
    seg = cum[hi] - cum[lo]
    t = (s - cum[lo]) / seg if seg > 1e-9 else 0.0
    return (pts[lo][0] + (pts[hi][0] - pts[lo][0]) * t, pts[lo][1] + (pts[hi][1] - pts[lo][1]) * t)


class Net:
    """Mutable road graph: chains (ways between junctions) over OSM and synthetic nodes."""

    def __init__(self, pos):
        self.pos = dict(pos)
        self.next_id = -1
        self.attach = {}        # node -> dict(y, ci, half) : end that touches the course
        self.closure = {}       # node -> dict : marked road end
        self.chains = []
        self.stats = collections.Counter()

    def new_node(self, xy):
        n = self.next_id
        self.next_id -= 1
        self.pos[n] = xy
        return n


def build_edges(ways, pos, cg, course_edge_set, elevated_nodes, clearance, stats):
    edges = {}
    for w in ways.values():
        cls = usable_way(w)
        if cls is None:
            continue
        nd = w['nodes']
        for a, b in zip(nd, nd[1:]):
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            if key in course_edge_set:
                stats['courseEdge'] += 1
                continue
            if a in elevated_nodes or b in elevated_nodes:
                stats['elevatedEdge'] += 1
                continue
            if cg.tree.query(pos[a])[0] > R_KEEP or cg.tree.query(pos[b])[0] > R_KEEP:
                continue
            prev = edges.get(key)
            if prev is not None and prev['cls'] <= cls:
                continue
            edges[key] = {'a': a, 'b': b, 'cls': cls, 'way': w['id'], 'c': 99.0}
    # alleys: exact clearance along the edge decides whether a car fits
    alley = [k for k, e in edges.items() if e['cls'] == 6]
    pts, owner = [], []
    for k in alley:
        a, b = pos[edges[k]['a']], pos[edges[k]['b']]
        m = max(1, int(math.ceil(math.dist(a, b) / 2.0)))
        for j in range(m + 1):
            t = j / m
            pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            owner.append(k)
    if pts:
        c = clearance(np.array(pts))
        worst = {}
        for k, v in zip(owner, c):
            if v < worst.get(k, 1e9):
                worst[k] = float(v)
        for k in alley:
            if worst[k] < ALLEY_MIN_CLEARANCE:
                del edges[k]
                stats['alleyTooNarrow'] += 1
            else:
                edges[k]['c'] = worst[k]
    stats['alleyKept'] = sum(1 for e in edges.values() if e['cls'] == 6)
    return edges


def build_chains(net, edges, ways, hard):
    adj = collections.defaultdict(list)
    for k, e in edges.items():
        adj[e['a']].append(k)
        adj[e['b']].append(k)
    used = set()

    def other(e, n):
        return e['b'] if e['a'] == n else e['a']

    for k0, e0 in edges.items():
        if k0 in used:
            continue
        nodes, keys = [e0['a'], e0['b']], [k0]
        used.add(k0)

        def step(n, last):
            if n in hard or len(adj[n]) != 2:
                return None
            nxt = [k for k in adj[n] if k != last]
            if len(nxt) != 1 or nxt[0] in used or edges[nxt[0]]['way'] != e0['way']:
                return None
            return nxt[0]

        while nodes[-1] != nodes[0]:
            k = step(nodes[-1], keys[-1])
            if k is None:
                break
            used.add(k)
            keys.append(k)
            nodes.append(other(edges[k], nodes[-1]))
        while nodes[-1] != nodes[0]:
            k = step(nodes[0], keys[0])
            if k is None:
                break
            used.add(k)
            keys.insert(0, k)
            nodes.insert(0, other(edges[k], nodes[0]))
        first = edges[keys[0]]
        if not (nodes[0] == first['a'] and nodes[1] == first['b']):
            nodes.reverse()
        t = ways[e0['way']]['tags']
        width, lanes = base_width(t)
        c = min(edges[k]['c'] for k in keys)
        if e0['cls'] == 6:
            width = max(4.0, min(6.0, 2 * c - 0.4))
        net.chains.append({'nodes': nodes, 'pts': [net.pos[n] for n in nodes], 'cls': e0['cls'], 'way': e0['way'],
                           'w': width, 'lanes': lanes, 'oneway': t.get('oneway'), 'name': t.get('name', ''), 'c': c})


def clip_by_course(net, cg, hard, terminals, node_y):
    """Cut every chain at the course ribbon edge. Parallel carriageways (half of the samples inside) are dropped
    whole, grazing contacts are ignored, and each cut end becomes a synthetic attach node on the course."""
    out = []
    for ch in net.chains:
        pts, nodes = ch['pts'], ch['nodes']
        cum = poly_cum(pts)
        length = cum[-1]
        if length < 1e-6:
            continue
        n = max(2, int(math.ceil(length)) + 1)
        ss = np.linspace(0.0, length, n)
        xy = np.column_stack([np.interp(ss, cum, [p[0] for p in pts]), np.interp(ss, cum, [p[1] for p in pts])])
        depth = cg.depth(xy)[0]
        ins = depth > 0
        for end, node in ((0, nodes[0]), (1, nodes[-1])):
            if node in terminals:           # the course ends here: the road simply continues straight
                if end == 0:
                    ins[ss < max(cg.half[0], 4.0) + 1.0] = False
                else:
                    ins[ss > length - max(cg.half[-1], 4.0) - 1.0] = False
        if ins.mean() >= PARALLEL_FRACTION and length >= PARALLEL_MIN_LEN:
            net.stats['parallelDropped'] += 1
            continue
        # contiguous runs of inside samples
        runs, i = [], 0
        while i < n:
            if ins[i]:
                j = i
                while j + 1 < n and ins[j + 1]:
                    j += 1
                runs.append((i, j))
                i = j + 1
            else:
                i += 1
        kept = []
        for i0, j0 in runs:
            touches = (i0 == 0 and nodes[0] in hard) or (j0 == n - 1 and nodes[-1] in hard)
            if not touches and float(depth[i0:j0 + 1].max()) < 2.0:
                net.stats['grazeIgnored'] += 1
                continue
            kept.append((i0, j0))
        if not kept:
            out.append(ch)
            continue

        def boundary(s_out, s_in):
            for _ in range(10):
                mid = (s_out + s_in) / 2
                p = point_at(pts, cum, mid)
                if cg.depth(np.array([p]))[0][0] > 0:
                    s_in = mid
                else:
                    s_out = mid
            return s_out

        cuts = []   # (s_start_inside, s_end_inside) in chain metres
        for i0, j0 in kept:
            a = 0.0 if i0 == 0 else boundary(float(ss[i0 - 1]), float(ss[i0]))
            b = length if j0 == n - 1 else boundary(float(ss[j0 + 1]), float(ss[j0]))
            cuts.append((a, b))
        segs, s0 = [], 0.0
        for a, b in cuts:
            segs.append((s0, a))
            s0 = b
        segs.append((s0, length))
        for sa, sb in segs:
            if sb - sa < 0.3:
                continue
            inner = [k for k in range(len(pts)) if sa + 1e-6 < cum[k] < sb - 1e-6]
            new_pts = [point_at(pts, cum, sa)] + [pts[k] for k in inner] + [point_at(pts, cum, sb)]
            new_nodes = ([nodes[0]] if sa <= 1e-9 else [None]) + [nodes[k] for k in inner] + ([nodes[-1]] if sb >= length - 1e-9 else [None])
            for idx in (0, -1):
                if new_nodes[idx] is None:
                    nid = net.new_node(new_pts[idx])
                    net.stats['syntheticCut'] += 1
                    d, fi = cg.tree.query(new_pts[idx])
                    net.attach[nid] = {'y': float(cg.y[fi]), 'ci': int(cg.idx[fi]), 'half': float(cg.half[fi]), 'fi': int(fi)}
                    new_nodes[idx] = nid
            child = dict(ch)
            child['nodes'], child['pts'] = new_nodes, new_pts
            out.append(child)
    net.chains = out
    # course nodes that survive as chain ends and are the course ends are attach points as they are
    for ch in net.chains:
        for node in (ch['nodes'][0], ch['nodes'][-1]):
            if node in terminals and node not in net.attach:
                d, fi = cg.tree.query(net.pos[node])
                net.attach[node] = {'y': node_y[node], 'ci': int(cg.idx[fi]), 'half': float(cg.half[fi]), 'fi': int(fi)}


def end_counts(net):
    cnt = collections.Counter()
    for ch in net.chains:
        cnt[ch['nodes'][0]] += 1
        cnt[ch['nodes'][-1]] += 1
    return cnt


def chain_len(ch):
    return poly_cum(ch['pts'])[-1]


def extend_leaves(net, cg, dead_end):
    cnt = end_counts(net)
    for ch in net.chains:
        for end in (0, -1):
            n = ch['nodes'][end]
            if cnt[n] != 1 or n in net.attach or n in net.closure:
                continue
            if dead_end(n) and chain_len(ch) >= DEAD_END_MIN:
                continue
            e = net.pos[n]
            d, fi = cg.tree.query(e)
            if cg.elev[fi]:
                continue
            half = float(cg.half[fi])
            if d - (half - 0.3) > EXTEND_MAX:
                continue
            prev = ch['pts'][1] if end == 0 else ch['pts'][-2]
            toward = (cg.xy[fi][0] - e[0], cg.xy[fi][1] - e[1])
            heading = (e[0] - prev[0], e[1] - prev[1])
            if toward[0] * heading[0] + toward[1] * heading[1] < 0.0:
                continue
            u = ((e[0] - cg.xy[fi][0]) / max(d, 1e-6), (e[1] - cg.xy[fi][1]) / max(d, 1e-6))
            r = min(d, half - 0.3)
            a = (cg.xy[fi][0] + u[0] * r, cg.xy[fi][1] + u[1] * r)
            nid = net.new_node(a)
            net.attach[nid] = {'y': float(cg.y[fi]), 'ci': int(cg.idx[fi]), 'half': half, 'fi': int(fi)}
            net.stats['extended'] += 1
            if math.dist(a, e) < 1.0:
                ch['nodes'][end], ch['pts'][end] = nid, a
            elif end == 0:
                ch['nodes'].insert(0, nid)
                ch['pts'].insert(0, a)
            else:
                ch['nodes'].append(nid)
                ch['pts'].append(a)


def cut_to_length(pts, length):
    cum = poly_cum(pts)
    if cum[-1] <= length:
        return list(pts)
    out = [p for p, c in zip(pts, cum) if c < length - 1e-6]
    out.append(point_at(pts, cum, length))
    return out


def oriented(chain, start):
    seq = list(zip(chain['nodes'], chain['pts']))
    if seq[0][0] != start:
        seq.reverse()
    return seq


def prune(net, dead_end):
    """Remove leaf branches that end where no road ends in OSM. Class <= 1 branches keep 40 m and get a closure."""
    while True:
        cnt = end_counts(net)
        by_node = collections.defaultdict(list)
        for i, ch in enumerate(net.chains):
            by_node[ch['nodes'][0]].append(i)
            if ch['nodes'][-1] != ch['nodes'][0]:
                by_node[ch['nodes'][-1]].append(i)
        found = None
        for i, ch in enumerate(net.chains):
            if ch['nodes'][0] == ch['nodes'][-1]:
                continue
            for leaf in (ch['nodes'][0], ch['nodes'][-1]):
                if cnt[leaf] != 1 or leaf in net.attach or leaf in net.closure:
                    continue
                seq, cur, entering = [i], ch, leaf
                joint = cur['nodes'][-1] if cur['nodes'][0] == entering else cur['nodes'][0]
                while joint not in net.attach and joint not in net.closure and cnt[joint] == 2 and len(seq) < 500:
                    nxt = [j for j in by_node[joint] if j not in seq]
                    if len(nxt) != 1:
                        break
                    seq.append(nxt[0])
                    cur, entering = net.chains[nxt[0]], joint
                    joint = cur['nodes'][-1] if cur['nodes'][0] == entering else cur['nodes'][0]
                path_nodes, path_pts, start = [], [], joint
                for j in reversed(seq):
                    for nd_, p_ in oriented(net.chains[j], start):
                        if path_nodes and nd_ == path_nodes[-1]:
                            continue
                        path_nodes.append(nd_)
                        path_pts.append(p_)
                    start = path_nodes[-1]
                if dead_end(leaf) and poly_cum(path_pts)[-1] >= DEAD_END_MIN:
                    continue
                found = (seq, path_nodes, path_pts)
                break
            if found:
                break
        if not found:
            return
        seq, path_nodes, path_pts = found
        head = net.chains[seq[-1]]
        total = poly_cum(path_pts)[-1]
        for j in seq:
            net.chains[j] = None
        net.chains = [c for c in net.chains if c is not None]
        if head['cls'] <= 1 and total > 3.0:
            cut = cut_to_length(path_pts, CLOSURE_KEEP)
            nid = net.new_node(cut[-1])
            net.chains.append({**head, 'nodes': path_nodes[:len(cut) - 1] + [nid], 'pts': cut})
            d = (cut[-1][0] - cut[-2][0], cut[-1][1] - cut[-2][1])
            ln = max(math.hypot(*d), 1e-6)
            net.closure[nid] = {'dx': d[0] / ln, 'dz': d[1] / ln, 'w': head['w']}
            net.stats['closures'] += 1
        else:
            net.stats['prunedBranches'] += 1


def drop_detached(net):
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for ch in net.chains:
        find(ch['nodes'][0])
        parent[find(ch['nodes'][0])] = find(ch['nodes'][-1])
    roots = {find(n) for n in net.attach if n in parent}
    keep = [ch for ch in net.chains if find(ch['nodes'][0]) in roots]
    net.stats['detachedChains'] = len(net.chains) - len(keep)
    net.chains = keep


def solve_heights(net, dem, fixed):
    nodes = {}
    for ch in net.chains:
        for n in ch['nodes']:
            nodes.setdefault(n, len(nodes))
    target = {n: float(max(dem(*net.pos[n]), 0.0)) + ROAD_OFFSET for n in nodes}
    unknown = [n for n in nodes if n not in fixed]
    idx = {n: i for i, n in enumerate(unknown)}
    lam = 0.004
    rows_i, cols_i, vals = [], [], []
    rhs = np.zeros(len(unknown))
    diag = np.full(len(unknown), lam)
    for n, i in idx.items():
        rhs[i] += lam * target[n]
    elist = []
    for ch in net.chains:
        for a, b in zip(ch['nodes'], ch['nodes'][1:]):
            elist.append((a, b))
            wgt = 1.0 / max(math.dist(net.pos[a], net.pos[b]), 5.0)
            for u, v in ((a, b), (b, a)):
                if u in idx:
                    diag[idx[u]] += wgt
                    if v in idx:
                        rows_i.append(idx[u]); cols_i.append(idx[v]); vals.append(-wgt)
                    else:
                        rhs[idx[u]] += wgt * fixed[v]
    A = sparse.coo_matrix((vals, (rows_i, cols_i)), shape=(len(unknown),) * 2).tocsr() + sparse.diags(diag)
    solved = spsolve(A.tocsc(), rhs) if unknown else np.zeros(0)
    y = {n: fixed[n] for n in nodes if n in fixed}
    for n, i in idx.items():
        y[n] = max(target[n] - 3.0, min(target[n] + 4.0, float(solved[i])))
    worst, steep = 0.0, 0
    for a, b in elist:
        g = abs(y[a] - y[b]) / max(math.dist(net.pos[a], net.pos[b]), 1.0)
        worst = max(worst, g)
        steep += g > 0.12
    return y, len(nodes), len(elist), worst, steep


def ribbon_folds(p, hw):
    """Segments whose side edge runs backwards: the ribbon folds there (same chord normals as the Unity builder)."""
    n = len(p)
    nrm = []
    for j in range(n):
        a, b = p[max(j - 1, 0)], p[min(j + 1, n - 1)]
        ln = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        nrm.append(((b[1] - a[1]) / ln, -(b[0] - a[0]) / ln))
    bad = []
    for i in range(n - 1):
        t = (p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1])
        for sign in (1.0, -1.0):
            e0 = (p[i][0] + sign * nrm[i][0] * hw, p[i][1] + sign * nrm[i][1] * hw)
            e1 = (p[i + 1][0] + sign * nrm[i + 1][0] * hw, p[i + 1][1] + sign * nrm[i + 1][1] * hw)
            if (e1[0] - e0[0]) * t[0] + (e1[1] - e0[1]) * t[1] < 0:
                bad.append(i)
                break
    return bad


def fillet_safe(xz, hh, hw, stats):
    """fillet_polyline for a road, but never with a radius the ribbon cannot follow; folds are removed by dropping vertices."""
    xz, hh = list(xz), list(hh)
    # a near-reversal with a short leg (a spur or an OSM kink) is a spike no ribbon can follow: drop that vertex
    i = 1
    while i < len(xz) - 1:
        a = (xz[i][0] - xz[i - 1][0], xz[i][1] - xz[i - 1][1])
        b = (xz[i + 1][0] - xz[i][0], xz[i + 1][1] - xz[i][1])
        la, lb = math.hypot(*a), math.hypot(*b)
        if la > 1e-6 and lb > 1e-6:
            turn = math.acos(max(-1.0, min(1.0, (a[0] * b[0] + a[1] * b[1]) / (la * lb))))
            if turn > math.radians(135) and min(la, lb) < 2 * hw + 2.0:
                del xz[i]
                del hh[i]
                stats['spikesRemoved'] += 1
                i = max(1, i - 1)
                continue
        i += 1
    pin = [i in (0, len(xz) - 1) for i in range(len(xz))]
    out, outh = fillet_polyline(xz, pin, [hw] * len(xz), hh, min_radius=max(2.3, 1.05 * hw))
    for _ in range(12):
        bad = ribbon_folds(out, hw)
        if not bad:
            break
        # remove the interior vertex with the shortest legs next to the first fold
        i = bad[0]
        cand = [k for k in (i, i + 1) if 0 < k < len(out) - 1]
        if not cand:
            break
        k = min(cand, key=lambda q: min(math.dist(out[q], out[q - 1]), math.dist(out[q], out[q + 1])))
        del out[k]
        del outh[k]
        stats['foldVerticesRemoved'] += 1
    return out, outh, len(ribbon_folds(out, hw))


def split_road(roads, road_info, k, s_split):
    """Cut road k at the vertex nearest to s_split; the second half becomes a new road (same attributes)."""
    r = roads[k]
    p3 = np.array(r['p']).reshape(-1, 3)
    cs_ = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p3[:, [0, 2]], axis=0).T))])
    if len(p3) < 3:
        return False
    v = int(np.argmin(np.abs(cs_[1:-1] - s_split))) + 1
    a_, b_ = dict(r), dict(r)
    a_['p'] = [round(float(x), 2) for q in p3[:v + 1] for x in q]
    b_['p'] = [round(float(x), 2) for q in p3[v:] for x in q]
    if r.get('ws') is not None:
        a_['ws'], b_['ws'] = r['ws'][:v + 1], r['ws'][v:]
    roads[k] = a_
    roads.append(b_)
    road_info.append(road_info[k])
    return True


def layer_conflicts(roads, xs, zs, ys, course_half):
    samples = []
    for i in range(len(xs)):
        samples.append((xs[i], zs[i], ys[i], course_half[i], -1, 0.0))
    for k, r in enumerate(roads):
        p3 = np.array(r['p']).reshape(-1, 3)
        cs_ = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p3[:, [0, 2]], axis=0).T))])
        for d in list(np.arange(0.0, cs_[-1], 3.0)) + [cs_[-1]]:
            samples.append((np.interp(d, cs_, p3[:, 0]), np.interp(d, cs_, p3[:, 2]), np.interp(d, cs_, p3[:, 1]), r['w'] / 2, k, d))
    arr = np.array(samples)
    tree = cKDTree(arr[:, :2])
    pairs = tree.query_pairs(r=2 * float(arr[:, 3].max()), output_type='ndarray')
    out = []
    for a, b in pairs:
        oa, ob = int(arr[a, 4]), int(arr[b, 4])
        if oa < 0 and ob < 0:
            continue
        if math.hypot(arr[a, 0] - arr[b, 0], arr[a, 1] - arr[b, 1]) > arr[a, 3] + arr[b, 3]:
            continue
        if not (1.0 < abs(arr[a, 2] - arr[b, 2]) <= 4.2):
            continue
        if oa == ob and abs(arr[a, 5] - arr[b, 5]) < 30.0:
            continue
        out.append((oa, ob, float(arr[a, 5]), float(arr[b, 5])))
    return out


def assign_layers(roads, road_info, xs, zs, ys, course_half, stats):
    """MeshCollider raycasts report one hit per collider, so a road lying 1-4 m under another surface in the same collider is
    invisible to the car's ground probe. Roads that overlap another surface in that height window get their own collider
    layer (road['L']); the course is layer 0 and never moves. A road that overlaps itself (a spiral) is cut in two first."""
    stats['selfOverlapSplits'] = 0
    for _ in range(8):
        selfs = [(oa, min(sa, sb), max(sa, sb)) for oa, ob, sa, sb in layer_conflicts(roads, xs, zs, ys, course_half) if oa == ob]
        if not selfs:
            break
        done = set()
        for k, lo, hi in sorted(selfs, key=lambda t: -t[0]):
            if k in done:
                continue
            done.add(k)
            if split_road(roads, road_info, k, (lo + hi) / 2):
                stats['selfOverlapSplits'] += 1
    conflicts = collections.defaultdict(set)
    fixed_off_zero = set()
    for oa, ob, _, _ in layer_conflicts(roads, xs, zs, ys, course_half):
        if oa < 0:
            fixed_off_zero.add(ob)
        elif ob < 0:
            fixed_off_zero.add(oa)
        elif oa != ob:
            conflicts[oa].add(ob)
            conflicts[ob].add(oa)
    layer = {}
    order = sorted(set(conflicts) | fixed_off_zero, key=lambda k: -len(conflicts[k]))
    for k in order:
        used = {layer.get(o, 0) for o in conflicts[k]}
        cand = 1 if k in fixed_off_zero else 0
        while cand in used:
            cand += 1
        layer[k] = cand
    for k, lay in layer.items():
        if lay:
            roads[k]['L'] = lay
    stats['layered'] = sum(1 for v in layer.values() if v)
    stats['maxLayer'] = max(layer.values(), default=0)


# --------------------------------------------------------------------------- main

def carve_under_roads(h, cols, rows, gx0, gz0, roads, xs, zs, ys, course_half, elevated, log_fn, margin=0.12):
    """The ground grid has 20 m cells, so a triangle can span a road and a hillside and rise through the ribbon (the jagged
    sawtooth outline, the axis-aligned notches in the alleys). Every road sample (centre, edges and 1.2 m beyond, every 2 m)
    gets the ground vertices of its triangle lowered until the interpolated ground is `margin` under the road.
    Heights only ever go down, so one pass is enough: a lowered vertex never un-fixes an earlier sample."""
    pts = []
    for r in roads:
        p = r['p']
        hw = r['w'] / 2 + 1.2
        for i in range(0, len(p) - 3, 3):
            a, b = p[i:i + 3], p[i + 3:i + 6]
            L = math.hypot(b[0] - a[0], b[2] - a[2])
            m = max(1, int(L / 2))
            dx, dz = b[0] - a[0], b[2] - a[2]
            ln = L or 1.0
            rx, rz = dz / ln, -dx / ln
            for k in range(m + 1):
                t = k / m
                x, y, z = a[0] + dx * t, a[1] + (b[1] - a[1]) * t, a[2] + dz * t
                for off in (-hw, -hw * 0.5, 0.0, hw * 0.5, hw):
                    pts.append((x + rx * off, z + rz * off, y))
    for i in range(len(xs) - 1):
        if elevated[i] or elevated[i + 1]:
            continue
        L = math.hypot(xs[i + 1] - xs[i], zs[i + 1] - zs[i])
        m = max(1, int(L / 2))
        dx, dz = xs[i + 1] - xs[i], zs[i + 1] - zs[i]
        ln = L or 1.0
        rx, rz = dz / ln, -dx / ln
        for k in range(m + 1):
            t = k / m
            x, y, z = xs[i] + dx * t, ys[i] + (ys[i + 1] - ys[i]) * t, zs[i] + dz * t
            hw = (course_half[i] + (course_half[i + 1] - course_half[i]) * t) + 3.5   # kerb and sidewalk included
            for off in (-hw, -hw * 0.6, -hw * 0.3, 0.0, hw * 0.3, hw * 0.6, hw):
                pts.append((x + rx * off, z + rz * off, y))
    a = np.array(pts, dtype=np.float64)
    gx = (a[:, 0] - gx0) / GRID
    gz = (a[:, 1] - gz0) / GRID
    c = np.clip(np.floor(gx).astype(int), 0, cols - 2)
    r_ = np.clip(np.floor(gz).astype(int), 0, rows - 2)
    tx = np.clip(gx - c, 0, 1)
    tz = np.clip(gz - r_, 0, 1)
    i00 = r_ * cols + c
    i10, i01, i11 = i00 + 1, i00 + cols, i00 + cols + 1
    lower = tx + tz <= 1.0          # triangles are (v00, v01, v10) and (v10, v01, v11), as the builder emits them
    va = np.where(lower, i00, i11)
    vb = np.where(lower, i10, i01)
    vc = np.where(lower, i01, i10)
    wb = np.where(lower, tx, 1 - tx)
    wc = np.where(lower, tz, 1 - tz)
    wa = 1.0 - wb - wc
    out = h.copy()
    for _ in range(2):                                   # second pass only re-checks (monotone), it never raises anything
        interp = wa * out[va] + wb * out[vb] + wc * out[vc]
        excess = interp - (a[:, 2] - margin)
        bad = excess > 1e-4
        if not bad.any():
            break
        for vv in (va, vb, vc):
            np.minimum.at(out, vv[bad], out[vv[bad]] - excess[bad])
    interp = wa * out[va] + wb * out[vb] + wc * out[vc]
    log_fn(f'CARVE samples={len(a)} violatingBefore={int((wa * h[va] + wb * h[vb] + wc * h[vc] - (a[:, 2] - margin) > 1e-3).sum())} '
           f'violatingAfter={int((interp - (a[:, 2] - margin) > 1e-3).sum())} verticesLowered={int((out < h - 1e-6).sum())} maxLowered={float((h - out).max()):.2f} m')
    return out


def runs_with_way(p3, way_nodes, pos):
    """Positive when a road polyline (x, y, z rows) runs in the node order of its OSM way, negative when against it.
    Only road pieces within 3 m of the way count, because a chain can continue onto a neighbouring way."""
    way = np.array([pos[n] for n in way_nodes if n in pos], dtype=np.float64)
    if len(way) < 2:
        return 0.0
    a, d = way[:-1], way[1:] - way[:-1]
    len2 = np.maximum((d * d).sum(axis=1), 1e-9)
    xz = p3[:, [0, 2]]
    total = 0.0
    for p, q in zip(xz, xz[1:]):
        mid = (p + q) / 2
        t = np.clip(((mid - a) * d).sum(axis=1) / len2, 0.0, 1.0)
        dist = np.hypot(*(a + d * t[:, None] - mid).T)
        k = int(dist.argmin())
        if dist[k] <= 3.0:
            total += float((q - p) @ d[k]) / math.sqrt(len2[k])
    return total


def main():
    streets, ways, pos, buildings_raw, landcover, terrain, draft, geo = load_inputs()
    dem = Dem(terrain)
    geo_by_id = {f['id']: f for f in geo['features']}

    # ---- draft bridge heights by node id
    draft_h = {}
    for guide in draft['guides']:
        f = geo_by_id.get(int(guide['id']))
        if f and len(f['nodeIds']) == len(guide['points']):
            for n, p in zip(f['nodeIds'], guide['points']):
                draft_h[int(n)] = p['y']

    def ground_target(x, z):
        return float(np.maximum(dem(x, z), 0.0)) + ROAD_OFFSET

    # ---- course
    edges = build_course_edges(ways, pos)
    nodes = [edges[0][0]] + [b for _, b, _ in edges]
    edge_way = [w for _, _, w in edges]
    raw_xz = [pos[n] for n in nodes]
    raw_h = [draft_h.get(n, ground_target(*pos[n])) for n in nodes]
    # per vertex attributes come from the edge that starts at the vertex (last vertex reuses previous)
    attrs = [way_attr(ways[edge_way[min(i, len(edge_way) - 1)]]) for i in range(len(nodes))]
    kind_at = [a[0] for a in attrs]
    width_at = [a[1] for a in attrs]
    lanes_at = [a[2] for a in attrs]
    oneway_at = [a[3] for a in attrs]
    way_at = [edge_way[min(i, len(edge_way) - 1)] for i in range(len(nodes))]

    # attach other ways -> junction nodes on the course are pinned (never filleted)
    node_ways = collections.defaultdict(set)
    for w in ways.values():
        if w['tags'].get('highway') == 'service':
            continue
        for n in w['nodes']:
            node_ways[n].add(w['id'])
    course_way_ids = set(edge_way)
    pinned = [bool(node_ways[n] - course_way_ids) or i == 0 or i == len(nodes) - 1 for i, n in enumerate(nodes)]

    halfw_raw = [w / 2 for w in width_at]
    fx, fh = fillet_polyline(raw_xz, pinned, halfw_raw, raw_h)
    # Fillet re-emits points; rebuild per-vertex payloads by nearest original vertex
    orig_tree = cKDTree(np.array(raw_xz))
    payload = []
    node_of = {}
    for q in fx:
        d, i = orig_tree.query(q)
        payload.append(i)
        if d < 1e-6:
            node_of[len(payload) - 1] = nodes[i]
    # densify with payload index propagation (payload = nearest original vertex index, monotone)
    cx, ch, cp = [fx[0]], [fh[0]], [payload[0]]
    cnode = [node_of.get(0)]
    for i in range(1, len(fx)):
        d = math.dist(fx[i - 1], fx[i])
        k = max(1, int(math.ceil(d / RESAMPLE)))
        for j in range(1, k + 1):
            t = j / k
            cx.append((fx[i - 1][0] + (fx[i][0] - fx[i - 1][0]) * t, fx[i - 1][1] + (fx[i][1] - fx[i - 1][1]) * t))
            ch.append(fh[i - 1] + (fh[i] - fh[i - 1]) * t)
            cp.append(payload[i - 1] if j < k else payload[i])
            cnode.append(node_of.get(i) if j == k else None)
    n_pts = len(cx)
    # attributes by payload index (progressive: use the vertex the point is closest-before to)
    p_kind = [kind_at[min(p, len(kind_at) - 1)] for p in cp]
    p_width = np.array([width_at[min(p, len(width_at) - 1)] for p in cp])
    p_lanes = [lanes_at[min(p, len(lanes_at) - 1)] for p in cp]
    p_oneway = [oneway_at[min(p, len(oneway_at) - 1)] for p in cp]
    k = 5
    p_width = np.convolve(np.pad(p_width, (k, k), mode='edge'), np.ones(2 * k + 1) / (2 * k + 1), mode='valid')
    # points whose way is an approach ramp keep their own width (smoothing blurs 8 vs 18 only at joins)

    xs = np.array([p[0] for p in cx])
    zs = np.array([p[1] for p in cx])
    ys = np.array(ch)
    raw_grade = float(np.max(np.abs(np.diff(ys)) / np.maximum(np.hypot(np.diff(xs), np.diff(zs)), 1e-3)))
    half = SMOOTH_WINDOW // 2
    ys_s = np.array([ys[max(0, i - half):i + half + 1].mean() for i in range(n_pts)])
    ys = ys_s
    seg = np.hypot(np.diff(xs), np.diff(zs))
    for _ in range(2):
        for i in range(1, n_pts):
            lim = MAX_GRADE * seg[i - 1]
            ys[i] = max(ys[i - 1] - lim, min(ys[i - 1] + lim, ys[i]))
        for i in range(n_pts - 2, -1, -1):
            lim = MAX_GRADE * seg[i]
            ys[i] = max(ys[i + 1] - lim, min(ys[i + 1] + lim, ys[i]))
    course_grade = float(np.max(np.abs(np.diff(ys)) / np.maximum(seg, 1e-3)))
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    gaps = int(np.sum(seg > RESAMPLE * 1.6))
    dem_course = np.maximum(dem(xs, zs), 0.0) + GROUND_OFFSET
    elevated = (ys - dem_course) > ELEVATED
    log(f'COURSE length={total:.0f} m points={n_pts} breaks(>{RESAMPLE * 1.6:.0f}m)={gaps} '
        f'rawGrade={raw_grade:.3f} maxGrade={course_grade:.4f} elevatedPts={int(elevated.sum())} '
        f'kinds={dict(collections.Counter(p_kind))}')

    # pinned heights by OSM node id on the course
    node_y = {}
    for i, nd in enumerate(cnode):
        if nd is not None:
            node_y[nd] = float(ys[i])
    course_nodes = set(node_y)
    node_half = {}
    for i, nd in enumerate(cnode):
        if nd is not None:
            node_half[nd] = float(p_width[i]) / 2

    # towers: 200 m and 700 m along the suspension way (912 m)
    span = ways[SPAN_WAY]
    sa, sb = pos[span['nodes'][0]], pos[span['nodes'][-1]]
    span_len = math.dist(sa, sb)
    towers = []
    for frac in (200.0 / 912.0, 700.0 / 912.0):
        tx, tz = sa[0] + (sb[0] - sa[0]) * frac, sa[1] + (sb[1] - sa[1]) * frac
        i = int(np.argmin((xs - tx) ** 2 + (zs - tz) ** 2))
        towers.append({'x': round(tx, 2), 'y': round(float(ys[i]), 2), 'z': round(tz, 2), 's': round(float(cum[i]), 1)})
    log(f'TOWERS spacing={math.dist((towers[0]["x"], towers[0]["z"]), (towers[1]["x"], towers[1]["z"])):.0f} m (span way {span_len:.0f} m) deckY={towers[0]["y"]}')

    kinds_arr = np.array([KIND[k_] for k_ in p_kind])
    first_bridge = int(np.argmax(kinds_arr == KIND['bridge']))
    first_beach = int(np.argmax(kinds_arr == KIND['beach']))
    jumps = [
        {'name': '마린시티', 's': 0.0},
        {'name': '대교 진입', 's': round(float(cum[first_bridge]), 1)},
        {'name': '주탑', 's': round(towers[0]['s'] - 60, 1)},
        {'name': '광안리 해변', 's': round(float(cum[int(np.argmin((xs - 5350.0) ** 2 + (zs - 3560.0) ** 2))]), 1)},
        {'name': '민락', 's': round(total - 400, 1)},
    ]

    # ---- course sample lookup
    course_tree = cKDTree(np.column_stack([xs, zs]))

    # ---- network
    fine = CourseGeom(xs, zs, cum, ys, p_width, elevated)
    clearance = Clearance(buildings_raw)
    neighbours = collections.defaultdict(set)
    for w in ways.values():
        for a, b in zip(w['nodes'], w['nodes'][1:]):
            neighbours[a].add(b)
            neighbours[b].add(a)
    south, west, north, east = streets['bbox']
    box_min, box_max = project(west, south), project(east, north)

    def dead_end(n):
        """A node where OSM itself ends the road (not a cut by our radius, the cache box, or an excluded way)."""
        if n < 0 or len(neighbours[n]) > 1:
            return False
        x, z = pos[n]
        return min(x - box_min[0], box_max[0] - x, z - box_min[1], box_max[1] - z) >= 30.0

    course_edge_set = {(a, b) if a < b else (b, a) for a, b, _ in edges}
    terminals = {nodes[0], nodes[-1]}
    elevated_nodes = {nd for i, nd in enumerate(cnode) if nd is not None and elevated[i]}
    net = Net(pos)
    edge_stats = collections.Counter()
    graph_edges = build_edges(ways, pos, fine, course_edge_set, elevated_nodes, clearance, edge_stats)
    build_chains(net, graph_edges, ways, set(nodes))
    n_chains0 = len(net.chains)
    clip_by_course(net, fine, set(nodes), terminals, node_y)
    n_chains1 = len(net.chains)
    extend_leaves(net, fine, dead_end)
    prune(net, dead_end)
    drop_detached(net)
    cnt_end = end_counts(net)
    fixed_y = {n: a['y'] for n, a in net.attach.items()}
    for n in terminals:
        fixed_y[n] = node_y[n]
    net_y, n_nodes, n_edges, worst, steep = solve_heights(net, dem, fixed_y)
    s = collections.Counter(edge_stats)
    s.update(net.stats)
    log(f'NETWORK edges={len(graph_edges)} alleyKept={s["alleyKept"]} alleyTooNarrow={s["alleyTooNarrow"]} courseEdgesSkipped={s["courseEdge"]} '
        f'elevatedEdgesSkipped={s["elevatedEdge"]} chains={n_chains0}->{n_chains1} parallelDropped={s["parallelDropped"]} '
        f'grazeIgnored={s["grazeIgnored"]} syntheticCuts={s["syntheticCut"]} extended={s["extended"]} prunedBranches={s["prunedBranches"]} '
        f'closures={s["closures"]} detachedChains={s["detachedChains"]} chainsFinal={len(net.chains)}')
    log(f'NETWORK nodes={n_nodes} edges={n_edges} maxSideGrade={worst:.3f} edges>12%={steep}')

    big_nodes = {n for ch in net.chains if ch['cls'] <= 2 for n in (ch['nodes'][0], ch['nodes'][-1])}
    roads = []
    road_info = []
    mouths = []
    closures = []
    node_arms = collections.defaultdict(list)  # node -> list of (angle, half, y, xz)
    fold_left = 0
    flared = 0
    for ch in net.chains:
        nd = ch['nodes']
        width = round(ch['w'], 1)
        hw = width / 2
        xz = [net.pos[n] for n in nd]
        hh = [net_y[n] for n in nd]
        if len(xz) < 2 or polyline_len(xz) < 0.3:
            continue
        fxz, fhh, folds = fillet_safe(xz, hh, hw, net.stats)
        fold_left += folds
        dxz, dh, _ = densify(fxz, fhh, NET_RESAMPLE)
        # alley mouths on the course or on a larger road widen to 7 m over 8 m (where the buildings leave room)
        ends_wide = [0.0, 0.0]
        if ch['cls'] == 6:
            for k, (end, n) in enumerate(((0, nd[0]), (-1, nd[-1]))):
                if n not in net.attach and n not in big_nodes:
                    continue
                run = dxz if end == 0 else dxz[::-1]
                rc = poly_cum(run)
                probe = [point_at(run, rc, d) for d in np.arange(0.0, min(FLARE_LEN, rc[-1]) + 0.01, 1.0)]
                room = float(clearance(np.array(probe)).min())
                target = min(FLARE_WIDTH, 2 * (room - 0.2))
                if target > width + 0.4:
                    ends_wide[k] = target
        ws = None
        if any(ends_wide):
            flared += 1
            for k, end in enumerate((0, -1)):
                if not ends_wide[k]:
                    continue
                for d in (4.0, FLARE_LEN):
                    L = poly_cum(dxz)[-1]
                    if L <= d + 1.0:
                        continue
                    sd = d if end == 0 else L - d
                    cc = poly_cum(dxz)
                    if any(abs(c - sd) < 0.5 for c in cc):
                        continue
                    i = max(j for j in range(len(cc)) if cc[j] < sd)
                    t = (sd - cc[i]) / (cc[i + 1] - cc[i])
                    dxz.insert(i + 1, (dxz[i][0] + (dxz[i + 1][0] - dxz[i][0]) * t, dxz[i][1] + (dxz[i + 1][1] - dxz[i][1]) * t))
                    dh.insert(i + 1, dh[i] + (dh[i + 1] - dh[i]) * t)
            cc = poly_cum(dxz)
            L = cc[-1]
            ws = []
            for c in cc:
                v = width
                if ends_wide[0]:
                    v = max(v, width + (ends_wide[0] - width) * max(0.0, 1.0 - c / FLARE_LEN))
                if ends_wide[1]:
                    v = max(v, width + (ends_wide[1] - width) * max(0.0, 1.0 - (L - c) / FLARE_LEN))
                ws.append(round(v, 2))
        flat = []
        for (x, z), y in zip(dxz, dh):
            flat += [round(x, 2), round(y, 2), round(z, 2)]
        road = {'cls': ch['cls'], 'w': width, 'lanes': ch['lanes'], 'oneway': int(ch['oneway'] in ('yes', '1', 'true')),
                'way': ch['way'], 'p': flat}
        if ws is not None:
            road['ws'] = ws
        roads.append(road)
        road_info.append((ch['name'], ch['oneway']))
        for end, n in ((0, nd[0]), (-1, nd[-1])):
            a_, b_ = (dxz[0], dxz[1]) if end == 0 else (dxz[-1], dxz[-2])
            end_half = (ws[end] if ws is not None else width) / 2
            ang = math.degrees(math.atan2(b_[0] - a_[0], b_[1] - a_[1]))
            if n in net.attach:
                ln = math.hypot(b_[0] - a_[0], b_[1] - a_[1]) or 1.0
                at = net.attach[n]
                mouths.append({'x': round(a_[0], 2), 'y': round(dh[end], 2), 'z': round(a_[1], 2), 'half': round(end_half, 2),
                               'cls': ch['cls'], 'dx': round((b_[0] - a_[0]) / ln, 3), 'dz': round((b_[1] - a_[1]) / ln, 3), 'ci': int(course_tree.query(a_)[1])})
            elif n in net.closure:
                c = net.closure[n]
                closures.append({'x': round(a_[0], 2), 'y': round(dh[end], 2), 'z': round(a_[1], 2), 'dx': round(c['dx'], 3),
                                 'dz': round(c['dz'], 3), 'w': round(width, 1)})
            else:
                node_arms[n].append((ang, end_half, net_y[n], net.pos[n]))
    assign_layers(roads, road_info, xs, zs, ys, p_width / 2, net.stats)
    junctions = []
    for n, arms in node_arms.items():
        if len(arms) < 2:
            continue
        x, z = arms[0][3]
        flat = []
        for ang, hw_, _, _ in arms:
            flat += [round(ang, 1), round(hw_, 1)]
        junctions.append({'x': round(x, 2), 'y': round(arms[0][2], 2), 'z': round(z, 2), 'a': flat})
    by_class = collections.Counter()
    for r in roads:
        by_class[r['cls']] += polyline_len([(r['p'][i], r['p'][i + 2]) for i in range(0, len(r['p']), 3)]) / 1000
    log(f'NETWORK roads={len(roads)} lengthKm={sum(by_class.values()):.1f} byClassKm={ {k: round(v, 1) for k, v in sorted(by_class.items())} } '
        f'junctions={len(junctions)} mouths={len(mouths)} closures={len(closures)} flaredAlleys={flared} '
        f'selfOverlapSplits={net.stats["selfOverlapSplits"]} collisionLayers(roads moved off layer 0)={net.stats["layered"]} maxLayer={net.stats["maxLayer"]} spikesRemoved={net.stats["spikesRemoved"]} foldVerticesRemoved={net.stats["foldVerticesRemoved"]} foldsLeft={fold_left} trueDeadEndLeaves={sum(1 for n, c in cnt_end.items() if c == 1 and n not in net.attach and n not in net.closure)}')

    # ---- traffic corridors: secondary-or-higher side roads within 520 m of the course, in the way direction,
    # chained only through same-name, same-lane pieces; two-way roads give one corridor per direction
    segs = []
    for r, (nm, ow) in zip(roads, road_info):
        if r['cls'] > 1:
            continue
        p3 = np.array(r['p']).reshape(-1, 3)
        if course_tree.query(p3[:, [0, 2]])[0].min() > NEAR:
            continue
        if ow in ('yes', '1', 'true', '-1'):
            # prune() can leave a kept stub in reverse node order, so the legal direction comes from the OSM way, not from the polyline
            along = runs_with_way(p3, ways[r['way']]['nodes'], pos)
            dirs = [p3 if (along >= 0) == (ow != '-1') else p3[::-1]]
        else:
            dirs = [p3, p3[::-1]]
        lanes = [min(r['w'] * 0.25, 3.6)]
        if ow in ('yes', '1', 'true', '-1') and r['w'] >= 7.4:
            lanes = [r['w'] * 0.25, -r['w'] * 0.25]
        for d_ in dirs:
            for ln in lanes:
                segs.append({'name': nm, 'p': d_, 'w': r['w'], 'lane': ln, 'next': None, 'prev': False})
    for a_ in segs:
        best = None
        for b_ in segs:
            if b_ is a_ or b_['name'] != a_['name'] or b_['lane'] != a_['lane'] or b_['prev']:
                continue
            gap = float(np.hypot(*(a_['p'][-1][[0, 2]] - b_['p'][0][[0, 2]])))
            if gap > 4.0:
                continue
            ta = a_['p'][-1][[0, 2]] - a_['p'][-2][[0, 2]]
            tb = b_['p'][1][[0, 2]] - b_['p'][0][[0, 2]]
            cosang = float(ta @ tb / (np.linalg.norm(ta) * np.linalg.norm(tb) + 1e-9))
            if cosang < 0.35:
                continue
            if best is None or gap < best[0]:
                best = (gap, b_)
        if best:
            a_['next'] = best[1]
            best[1]['prev'] = True
    corridors = []
    for a_ in segs:
        if a_['prev']:
            continue
        pts_c = [a_['p']]
        cur, guard = a_['next'], 0
        while cur is not None and guard < 200:
            pts_c.append(cur['p'][1:])
            cur, guard = cur['next'], guard + 1
        arr = np.vstack(pts_c)
        if polyline_len([(q[0], q[2]) for q in arr]) < 30:
            continue
        flat = [round(float(v), 2) for q in arr for v in q]
        corridors.append({'lane': round(a_['lane'], 2), 'w': a_['w'], 'p': flat})
    stage(DATA / 'BusanSliceCorridors.json', json.dumps({'corridors': corridors}, separators=(',', ':'), allow_nan=False))
    log(f'CORRIDORS count={len(corridors)} totalKm={sum(polyline_len([(c["p"][i], c["p"][i + 2]) for i in range(0, len(c["p"]), 3)]) for c in corridors) / 1000:.1f}')

    # side-street ribbons overlapping the course ribbon (other than at junction mouths)
    cw = p_width / 2
    road_samples = []   # x, z, y, half, elevated, alley
    for i in range(n_pts):
        road_samples.append((xs[i], zs[i], ys[i], cw[i], bool(elevated[i]), 0.0))
    for r in roads:
        p = r['p']
        pts3 = [(p[i], p[i + 1], p[i + 2]) for i in range(0, len(p), 3)]
        for a, b in zip(pts3, pts3[1:]):
            d = math.dist((a[0], a[2]), (b[0], b[2]))
            m = max(1, int(d / 6))
            for k_ in range(m):
                t = k_ / m
                road_samples.append((a[0] + (b[0] - a[0]) * t, a[2] + (b[2] - a[2]) * t, a[1] + (b[1] - a[1]) * t, r['w'] / 2, False, float(r['cls'] == 6)))
        road_samples.append((pts3[-1][0], pts3[-1][2], pts3[-1][1], r['w'] / 2, False, float(r['cls'] == 6)))
    rs = np.array(road_samples, dtype=np.float64)
    road_tree = cKDTree(rs[:, :2])

    # ---- ground grid
    minx, maxx = xs.min() - GROUND_MARGIN, xs.max() + GROUND_MARGIN
    minz, maxz = zs.min() - GROUND_MARGIN, zs.max() + GROUND_MARGIN
    gx0 = math.floor(minx / GRID) * GRID
    gz0 = math.floor(minz / GRID) * GRID
    cols = int((maxx - gx0) / GRID) + 2
    rows = int((maxz - gz0) / GRID) + 2
    gxs = gx0 + np.arange(cols) * GRID
    gzs = gz0 + np.arange(rows) * GRID
    GX, GZ = np.meshgrid(gxs, gzs)
    P = np.column_stack([GX.ravel(), GZ.ravel()])
    demv = np.maximum(dem(P[:, 0], P[:, 1]), 0.0)
    land_target = np.maximum(demv + GROUND_OFFSET, 0.5)

    # sea/land by coastline direction rule (land on the left of the way direction)
    csamp, ctan = [], []
    for f in geo['features']:
        if f['tags'].get('natural') != 'coastline':
            continue
        q = [project(*c) for c in f['coordinates']]
        if not any(minx - 3000 < a[0] < maxx + 3000 and minz - 3000 < a[1] < maxz + 3000 for a in q):
            continue
        for a, b in zip(q, q[1:]):
            d = math.dist(a, b)
            if d < 1e-6:
                continue
            m = max(1, int(d / 10))
            for j in range(m):
                tt = j / m
                csamp.append((a[0] + (b[0] - a[0]) * tt, a[1] + (b[1] - a[1]) * tt))
                ctan.append(((b[0] - a[0]) / d, (b[1] - a[1]) / d))
    csamp = np.array(csamp)
    ctan = np.array(ctan)
    ctree = cKDTree(csamp)
    dco, ico = ctree.query(P)
    vec = P - csamp[ico]
    cross = ctan[ico, 0] * vec[:, 1] - ctan[ico, 1] * vec[:, 0]
    is_sea = cross < 0
    # coastline-less water: DEM deep negative is always sea
    is_sea |= dem(P[:, 0], P[:, 1]) < -6.0

    # landcover polygons
    def polys(pred):
        out = []
        for el in landcover['elements']:
            if pred(el['tags']):
                ring = np.array([proj_g(g) for g in el['geometry']])
                if len(ring) >= 3:
                    out.append(ring)
        return out

    def inside(ring_list):
        m = np.zeros(len(P), dtype=bool)
        for ring in ring_list:
            lo, hi = ring.min(0), ring.max(0)
            sel = np.where((P[:, 0] >= lo[0]) & (P[:, 0] <= hi[0]) & (P[:, 1] >= lo[1]) & (P[:, 1] <= hi[1]))[0]
            if len(sel):
                m[sel] |= MplPath(ring).contains_points(P[sel])
        return m

    beach_rings = polys(lambda t: t.get('natural') in ('beach', 'sand'))
    water_rings = polys(lambda t: t.get('natural') == 'water')
    park_rings = polys(lambda t: t.get('leisure') in ('park', 'garden', 'playground') or t.get('landuse') in ('grass', 'recreation_ground', 'cemetery'))
    wood_rings = polys(lambda t: t.get('natural') == 'wood' or t.get('landuse') == 'forest')
    in_beach, in_water, in_park, in_wood = inside(beach_rings), inside(water_rings), inside(park_rings), inside(wood_rings)
    is_sea |= in_water
    log(f'LANDCOVER beachPolys={len(beach_rings)} water={len(water_rings)} park={len(park_rings)} wood={len(wood_rings)} '
        f'ground={cols}x{rows} seaVerts={int(is_sea.sum())}/{len(P)}')

    # flatten around roads (non-elevated samples only)
    h = land_target.copy()
    flat_idx = np.where(~rs[:, 4].astype(bool))[0]
    if len(flat_idx):
        fs_ = rs[flat_idx]
        edge_ = np.where(fs_[:, 5] > 0, ALLEY_FLAT_EDGE, FLAT_EDGE)
        blend_ = np.where(fs_[:, 5] > 0, ALLEY_BLEND, BLEND)
        reach = float(fs_[:, 3].max()) + FLAT_EDGE + BLEND
        dist, ids = cKDTree(fs_[:, :2]).query(P, k=24, distance_upper_bound=reach)
        valid = np.isfinite(dist) & ~is_sea[:, None]
        ids = np.where(np.isfinite(dist), ids, 0)
        d = dist - fs_[ids, 3]
        u = np.clip(1.0 - (d - edge_[ids]) / blend_[ids], 0.0, 1.0)
        w_all = np.where(valid, np.where(d <= edge_[ids], 1.0, u * u * (3 - 2 * u)), 0.0)
        best = np.argmax(w_all - 1e-6 * d, axis=1)
        rows_ = np.arange(len(P))
        bw = w_all[rows_, best]
        by = fs_[ids[rows_, best], 2] - 0.25
        h = np.where(bw > 0, h * (1 - bw) + by * bw, h)
    # beach profile and sea floor
    near_coast_land = (~is_sea) & (dco < 80)
    beachish = (in_beach | ((dco < 45) & (cross >= 0) & (land_target < 6.5))) & ~is_sea
    sd = np.where(is_sea, -dco, dco)
    h = np.where(beachish & (dco < 80), np.minimum(h, 0.07 * dco + 0.05), h)
    # continuous through the waterline, so the shoreline follows the coastline instead of grid steps
    h = np.where(is_sea, np.maximum(-0.05 + 0.07 * sd, -8.0), h)
    cls = np.zeros(len(P), dtype=int)
    cls[(h > 38) & ~is_sea] = CLASS_IDS['forest']
    cls[in_wood & ~is_sea] = CLASS_IDS['forest']
    cls[in_park & ~is_sea] = CLASS_IDS['park']
    cls[beachish] = CLASS_IDS['beach']
    cls[is_sea] = CLASS_IDS['sea']
    if beachish.any():
        near_sand, _ = cKDTree(P[beachish]).query(P)
        cls[is_sea & (near_sand < 45) & (dco < 26)] = CLASS_IDS['beach']   # sand continues under the waterline
    h = carve_under_roads(h, cols, rows, gx0, gz0, roads, xs, zs, ys, p_width / 2, elevated, log)
    ground_json = {'x0': gx0, 'z0': gz0, 'step': GRID, 'cols': cols, 'rows': rows,
                   'h': [round(float(v), 2) for v in h], 'c': [int(v) for v in cls]}
    stage(DATA / 'BusanSliceGround.json', json.dumps(ground_json, separators=(',', ':'), allow_nan=False))

    def ground_at(x, z):
        gx = (x - gx0) / GRID
        gz = (z - gz0) / GRID
        c = int(max(0, min(cols - 2, math.floor(gx))))
        r = int(max(0, min(rows - 2, math.floor(gz))))
        tx, tz = max(0.0, min(1.0, gx - c)), max(0.0, min(1.0, gz - r))
        H = h.reshape(rows, cols)
        return float((H[r, c] * (1 - tx) + H[r, c + 1] * tx) * (1 - tz) + (H[r + 1, c] * (1 - tx) + H[r + 1, c + 1] * tx) * tz)

    def is_sea_at(x, z):
        c = int(max(0, min(cols - 1, round((x - gx0) / GRID))))
        r = int(max(0, min(rows - 1, round((z - gz0) / GRID))))
        return bool(is_sea[r * cols + c])

    # ---- occupancy grid (2 m) for roads
    OCC = 2.0
    ox0, oz0 = gx0, gz0
    ocols, orows = int((maxx - ox0) / OCC) + 2, int((maxz - oz0) / OCC) + 2
    occ = np.zeros((orows, ocols), dtype=np.uint8)  # 1 road, 2 elevated road, 4 building, 8 non-buildable land, 16 alley (blocks infill only)
    for s in rs:
        r_ = s[3] + 0.5
        c0, c1 = int((s[0] - r_ - ox0) / OCC), int((s[0] + r_ - ox0) / OCC)
        r0, r1 = int((s[1] - r_ - oz0) / OCC), int((s[1] + r_ - oz0) / OCC)
        if c0 < 0 or r0 < 0 or c1 >= ocols or r1 >= orows:
            continue
        yy, xx = np.mgrid[r0:r1 + 1, c0:c1 + 1]
        m = (ox0 + (xx + 0.5) * OCC - s[0]) ** 2 + (oz0 + (yy + 0.5) * OCC - s[1]) ** 2 <= r_ * r_
        occ[r0:r1 + 1, c0:c1 + 1][m] |= 2 if s[4] else (16 if s[5] > 0 else 1)

    def occ_at(x, z):
        c, r = int((x - ox0) / OCC), int((z - oz0) / OCC)
        if 0 <= c < ocols and 0 <= r < orows:
            return int(occ[r, c])
        return 0

    # ---- buildings
    beach_pts = np.column_stack([xs[kinds_arr == KIND['beach']], zs[kinds_arr == KIND['beach']]])
    beach_tree = cKDTree(beach_pts) if len(beach_pts) else None
    road_class_samples = []
    # nearest road with class >= tertiary (course counts) for facing edge
    major = [(xs[i], zs[i]) for i in range(0, n_pts, 1)]
    for r in roads:
        if r['cls'] <= 2:
            p = r['p']
            major += [(p[i], p[i + 2]) for i in range(0, len(p), 3)]
    major_tree = cKDTree(np.array(major))

    out_b = []
    stats = collections.Counter()
    skip_types = SKIP_TYPES
    occ_b = np.zeros_like(occ)
    for el in buildings_raw['elements']:
        t = el.get('tags', {})
        btype = t.get('building', 'yes')
        if btype in skip_types:
            stats['skipType'] += 1
            continue
        ring = [proj_g(g) for g in el['geometry']]
        if ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) < 3:
            continue
        cxm = sum(q[0] for q in ring) / len(ring)
        czm = sum(q[1] for q in ring) / len(ring)
        if course_tree.query((cxm, czm))[0] > NEAR:
            stats['farFromCourse'] += 1
            continue
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2
        if area < 25:
            stats['tiny'] += 1
            continue
        # footprint vs roads: vertices, edge midpoints, centroid
        probes = list(ring) + [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(ring, ring[1:] + ring[:1])] + [(cxm, czm)]
        flags = [occ_at(*q) for q in probes]
        if any(f & 2 for f in flags):
            stats['overlapElevatedRoad'] += 1
            continue
        if any(f & 1 for f in flags):
            stats['overlapRoad'] += 1
            if course_tree.query((cxm, czm))[0] <= 450.0:
                stats['overlapRoadWithin450'] += 1
            continue
        if any(f & 16 for f in flags):
            stats['nearAlley'] += 1     # kept: alleys never remove buildings (their width already respects the walls)
        gh = [ground_at(*q) for q in ring]
        if is_sea_at(cxm, czm) or min(gh) < 0.15:
            stats['inWater'] += 1
            continue
        if max(gh) - min(gh) > 9.0:
            stats['steepSite'] += 1
            continue
        height, real = None, False
        for key in ('height', 'building:height'):
            if t.get(key):
                try:
                    height = float(str(t[key]).lower().replace('m', '').strip())
                    real = True
                    break
                except ValueError:
                    pass
        if height is None and t.get('building:levels'):
            try:
                height = float(t['building:levels']) * 3.1
                real = True
            except ValueError:
                pass
        rnd = random.Random(el['id'])
        db = beach_tree.query((cxm, czm))[0] if beach_tree is not None else 999
        if height is None:
            if db < 45 and area > 180:
                height = 20 + rnd.random() * 25
            elif btype in ('apartments', 'residential') and area > 350:
                height = 28 + rnd.random() * 32
            elif btype in ('commercial', 'retail', 'hotel', 'office', 'supermarket', 'public') and area > 300:
                height = 18 + rnd.random() * 25
            elif area > 900:
                height = 22 + rnd.random() * 26
            elif area > 350:
                height = 13 + rnd.random() * 14
            else:
                height = 9 + rnd.random() * 8
        height = max(4.0, min(height, 330.0))
        dmajor, _ = major_tree.query((cxm, czm))
        if height >= 60:
            style = 'glass' if (btype in ('commercial', 'office', 'hotel', 'yes') and not real or height > 120) and rnd.random() < 0.55 else 'apartment'
        elif height >= 30 or (height >= 22 and dmajor >= 40):
            style = 'apartment'
        elif dmajor < 40:
            style = 'shop'
        else:
            style = rnd.choice(['villa_brick', 'villa_gray', 'villa_ivory', 'brick', 'plaster'])
        # facing edge: nearest edge midpoint to the nearest major road sample
        mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(ring, ring[1:] + ring[:1])]
        dist_e = [major_tree.query(m)[0] for m in mids]
        edge = int(np.argmin(dist_e))
        out_b.append({'h': round(height, 1), 'b': round(min(gh) - 0.5, 2), 'real': int(real), 'st': style, 'e': edge,
                      'de': round(float(dist_e[edge]), 1), 'p': [round(v, 2) for q in ring for v in q]})
        stats['real' if real else 'estimated'] += 1
        # building occupancy for infill
        lo = (min(q[0] for q in ring), min(q[1] for q in ring))
        hi = (max(q[0] for q in ring), max(q[1] for q in ring))
        poly = MplPath(np.array(ring))
        c0, c1 = int((lo[0] - 2 - ox0) / OCC), int((hi[0] + 2 - ox0) / OCC)
        r0, r1 = int((lo[1] - 2 - oz0) / OCC), int((hi[1] + 2 - oz0) / OCC)
        if c0 >= 0 and r0 >= 0 and c1 < ocols and r1 < orows:
            yy, xx = np.mgrid[r0:r1 + 1, c0:c1 + 1]
            pts_ = np.column_stack([(ox0 + (xx.ravel() + 0.5) * OCC), (oz0 + (yy.ravel() + 0.5) * OCC)])
            m = poly.contains_points(pts_, radius=-1.5).reshape(xx.shape) | poly.contains_points(pts_, radius=1.5).reshape(xx.shape)
            occ_b[r0:r1 + 1, c0:c1 + 1][m] = 4
    log(f'BUILDINGS kept={len(out_b)} real={stats["real"]} estimated={stats["estimated"]} '
        f'removedOverlapRoad={stats["overlapRoad"]} (within 450 m: {stats["overlapRoadWithin450"]}, baseline 690) nearAlleyKept={stats["nearAlley"]} removedOverlapViaduct={stats["overlapElevatedRoad"]} '
        f'inWater={stats["inWater"]} steep={stats["steepSite"]} far={stats["farFromCourse"]} tiny={stats["tiny"]} skipType={stats["skipType"]}')

    # ---- infill parcels along the course (only real empty lots)
    in_park_any = in_park | in_wood
    park_grid_ok = lambda x, z: True
    infill = 0
    rnd = random.Random(20261109)
    seg_dir = np.gradient(np.column_stack([xs, zs]), axis=0)
    seg_dir /= np.maximum(np.linalg.norm(seg_dir, axis=1, keepdims=True), 1e-6)
    last_at = {1: -999.0, -1: -999.0}
    for i in range(2, n_pts - 2):
        if elevated[i] or p_kind[i] == 'bridge' or p_kind[i] == 'approach':
            continue
        for sign in (1, -1):
            if cum[i] - last_at[sign] < 14:
                continue
            dx, dz = seg_dir[i]
            nx, nz = dz * sign, -dx * sign       # right = +1
            width = rnd.uniform(12, 24)
            depth = rnd.uniform(12, 20)
            off = p_width[i] / 2 + 5.5 + (1.5 if p_kind[i] != 'beach' else 3.0) + depth / 2
            cxp, czp = xs[i] + nx * off, zs[i] + nz * off
            # test occupancy cells over the parcel rectangle
            ok = True
            pts_ = []
            for a in np.linspace(-width / 2, width / 2, 5):
                for b in np.linspace(-depth / 2, depth / 2, 4):
                    pts_.append((cxp + dx * a + nx * b, czp + dz * a + nz * b))
            for q in pts_:
                if occ_at(*q) or is_sea_at(*q) or ground_at(*q) < 0.6:
                    ok = False
                    break
                c, r = int((q[0] - ox0) / OCC), int((q[1] - oz0) / OCC)
                if not (0 <= c < ocols and 0 <= r < orows) or occ_b[r, c]:
                    ok = False
                    break
                gi = min(rows - 1, max(0, round((q[1] - gz0) / GRID))) * cols + min(cols - 1, max(0, round((q[0] - gx0) / GRID)))
                if cls[gi] in (CLASS_IDS['beach'], CLASS_IDS['park'], CLASS_IDS['forest']):
                    ok = False
                    break
            if not ok:
                continue
            corners = [(cxp - dx * width / 2 - nx * depth / 2, czp - dz * width / 2 - nz * depth / 2),
                       (cxp + dx * width / 2 - nx * depth / 2, czp + dz * width / 2 - nz * depth / 2),
                       (cxp + dx * width / 2 + nx * depth / 2, czp + dz * width / 2 + nz * depth / 2),
                       (cxp - dx * width / 2 + nx * depth / 2, czp - dz * width / 2 + nz * depth / 2)]
            if sign < 0:
                corners = corners[::-1]
            gh = [ground_at(*q) for q in corners]
            height = rnd.choice([9, 12, 15, 18, 21, 24]) if p_kind[i] != 'beach' else rnd.uniform(14, 28)
            style = 'shop' if height < 28 else 'apartment'
            out_b.append({'h': round(height, 1), 'b': round(min(gh) - 0.5, 2), 'real': 0, 'st': style, 'e': 0, 'de': 0.0,
                          'p': [round(v, 2) for q in corners for v in q], 'infill': 1})
            infill += 1
            last_at[sign] = cum[i] + width * 0.9
            lo = (min(q[0] for q in corners), min(q[1] for q in corners))
            hi = (max(q[0] for q in corners), max(q[1] for q in corners))
            c0, c1 = int((lo[0] - ox0) / OCC), int((hi[0] - ox0) / OCC)
            r0, r1 = int((lo[1] - oz0) / OCC), int((hi[1] - oz0) / OCC)
            occ_b[r0:r1 + 1, c0:c1 + 1] = 4
    course_infill = infill

    def parcel_corners(x, z, dx, dz, sign, setback, width, depth):
        """Rectangle beside a road, or None when it would sit on a road, water, park, beach, forest, a building or a slope."""
        nx, nz = dz * sign, -dx * sign
        off = setback + depth / 2
        cxp, czp = x + nx * off, z + nz * off
        for a in np.linspace(-width / 2, width / 2, 5):
            for b in np.linspace(-depth / 2, depth / 2, 4):
                q = (cxp + dx * a + nx * b, czp + dz * a + nz * b)
                if occ_at(*q) or is_sea_at(*q) or ground_at(*q) < 0.6:
                    return None
                c, r = int((q[0] - ox0) / OCC), int((q[1] - oz0) / OCC)
                if not (0 <= c < ocols and 0 <= r < orows) or occ_b[r, c]:
                    return None
                gi = min(rows - 1, max(0, round((q[1] - gz0) / GRID))) * cols + min(cols - 1, max(0, round((q[0] - gx0) / GRID)))
                if cls[gi] in (CLASS_IDS['beach'], CLASS_IDS['park'], CLASS_IDS['forest']):
                    return None
        corners = [(cxp - dx * width / 2 - nx * depth / 2, czp - dz * width / 2 - nz * depth / 2),
                   (cxp + dx * width / 2 - nx * depth / 2, czp + dz * width / 2 - nz * depth / 2),
                   (cxp + dx * width / 2 + nx * depth / 2, czp + dz * width / 2 + nz * depth / 2),
                   (cxp - dx * width / 2 + nx * depth / 2, czp - dz * width / 2 + nz * depth / 2)]
        if sign < 0:
            corners = corners[::-1]
        gh = [ground_at(*q) for q in corners]
        if max(gh) - min(gh) > 5.0:
            return None
        return corners, min(gh)

    # side roads (class <= 3, within 400 m of the course), nearest first so a cap keeps the parcels closest to the player
    side_rnd = random.Random(20261110)
    cand = []
    for r in roads:
        if r['cls'] > 3:
            continue
        p3 = np.array(r['p']).reshape(-1, 3)
        dmin = float(course_tree.query(p3[:, [0, 2]])[0].min())
        if dmin <= INFILL_SIDE_RANGE:
            cand.append((dmin, r['way'], r, p3))
    cand.sort(key=lambda c: (c[0], c[1]))
    side_infill = 0
    for dmin, _, r, p3 in cand:
        if side_infill >= INFILL_SIDE_MAX:
            break
        seg = np.hypot(*np.diff(p3[:, [0, 2]], axis=0).T)
        cs_ = np.concatenate([[0.0], np.cumsum(seg)])
        half_r = r['w'] / 2
        last = {1: -999.0, -1: -999.0}
        sd = 5.0
        while sd < cs_[-1] - 5.0:
            i = int(min(np.searchsorted(cs_, sd), len(cs_) - 1))
            i = max(i, 1)
            tx, tz = p3[i, 0] - p3[i - 1, 0], p3[i, 2] - p3[i - 1, 2]
            tl = math.hypot(tx, tz)
            sd += 5.0
            if tl < 1e-6:
                continue
            dx, dz = tx / tl, tz / tl
            x0_, z0_ = np.interp(sd - 5.0, cs_, p3[:, 0]), np.interp(sd - 5.0, cs_, p3[:, 2])
            for sign in (1, -1):
                if sd - 5.0 < last[sign]:
                    continue
                major = r['cls'] <= 2
                width = side_rnd.uniform(14, 26) if major else side_rnd.uniform(9, 16)
                depth = side_rnd.uniform(12, 20) if major else side_rnd.uniform(9, 14)
                got = parcel_corners(x0_, z0_, dx, dz, sign, half_r + (5.0 if major else 3.0), width, depth)
                if got is None:
                    continue
                corners, gmin = got
                floors = side_rnd.randint(5, 12) if major else side_rnd.randint(3, 5)
                height = floors * 3.1
                style = ('apartment' if height >= 30 else 'shop') if major else side_rnd.choice(['villa_brick', 'villa_gray', 'villa_ivory', 'brick', 'plaster'])
                out_b.append({'h': round(height, 1), 'b': round(gmin - 0.5, 2), 'real': 0, 'st': style, 'e': 0, 'de': 0.0,
                              'p': [round(v, 2) for q in corners for v in q], 'infill': 1})
                side_infill += 1
                last[sign] = sd - 5.0 + width * 0.9
                lo = (min(q[0] for q in corners), min(q[1] for q in corners))
                hi = (max(q[0] for q in corners), max(q[1] for q in corners))
                c0, c1 = int((lo[0] - ox0) / OCC), int((hi[0] - ox0) / OCC)
                r0, r1 = int((lo[1] - oz0) / OCC), int((hi[1] - oz0) / OCC)
                occ_b[r0:r1 + 1, c0:c1 + 1] = 4
    infill = course_infill + side_infill
    log(f'INFILL parcels={infill} (course side {course_infill}, side roads {side_infill}, cap {INFILL_SIDE_MAX})')
    # facing edge for infill: edge 0 faces the course
    # (corner order puts the road-facing edge first for sign>0; reversed ring keeps it at index 2 -> fixed up here)
    for b in out_b:
        if b.get('infill'):
            b['e'] = 0 if len(b['p']) == 8 else 0

    # ---- writes
    pts_json = []
    for i in range(n_pts):
        pts_json.append({'x': round(float(xs[i]), 2), 'y': round(float(ys[i]), 2), 'z': round(float(zs[i]), 2),
                         'w': round(float(p_width[i]), 1), 'k': KIND[p_kind[i]], 'l': int(p_lanes[i]),
                         'o': int(p_oneway[i]), 'el': int(elevated[i])})
    heading = math.degrees(math.atan2(xs[3] - xs[0], zs[3] - zs[0]))
    marine = None
    named_marine = [pos[n] for w in ways.values() if w['tags'].get('name') == '마린시티1로' for n in w['nodes']]
    if named_marine:
        marine = {'x': round(sum(p[0] for p in named_marine) / len(named_marine), 2), 'y': 0.0,
                  'z': round(sum(p[1] for p in named_marine) / len(named_marine), 2)}
    route_json = {
        'note': 'Demo slice course. Elevations are draft design values, not survey data.',
        'attribution': '© OpenStreetMap contributors | ODbL 1.0',
        'totalLengthMetres': round(total, 1),
        'spawnHeadingDegrees': round(heading, 2),
        'points': pts_json,
        'towers': towers,
        'jumps': jumps,
        'marineCityCenter': marine,
        'seaLevel': SEA_LEVEL,
    }
    stage(DATA / 'BusanSliceRoute.json', json.dumps(route_json, separators=(',', ':'), allow_nan=False))
    stage(DATA / 'BusanSliceNetwork.json', json.dumps({'roads': roads, 'junctions': junctions, 'mouths': mouths, 'closures': closures}, separators=(',', ':'), allow_nan=False))
    stage(DATA / 'BusanSliceBuildings.json', json.dumps({
        'attribution': buildings_raw['attribution'], 'buildings': out_b}, separators=(',', ':'), allow_nan=False))

    commit()

    # ---- plan view
    import matplotlib
    matplotlib.use('Agg')
    matplotlib.rcParams['font.family'] = ['Malgun Gothic', 'DejaVu Sans']
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection, PolyCollection
    fig, ax = plt.subplots(figsize=(22, 15), dpi=110)
    ax.set_facecolor('#cfe4f2')
    land_x = np.where(~is_sea.reshape(rows, cols))
    ax.imshow(np.where(is_sea.reshape(rows, cols), 0.0, 1.0), extent=(gx0 - GRID / 2, gx0 + (cols - 0.5) * GRID, gz0 - GRID / 2, gz0 + (rows - 0.5) * GRID),
              origin='lower', cmap='Greys', alpha=0.0)
    cmap = {0: '#ece8de', 1: '#bcd9ee', 2: '#f0dfa8', 3: '#cfe8b8', 4: '#a9c79a'}
    img = np.zeros((rows, cols, 3))
    for k_, col in cmap.items():
        img[cls.reshape(rows, cols) == k_] = matplotlib.colors.to_rgb(col)
    ax.imshow(img, extent=(gx0 - GRID / 2, gx0 + (cols - 0.5) * GRID, gz0 - GRID / 2, gz0 + (rows - 0.5) * GRID), origin='lower', interpolation='nearest')
    ax.add_collection(PolyCollection([np.array(b['p']).reshape(-1, 2) for b in out_b if not b.get('infill')],
                                     facecolors='#8d8f99', edgecolors='#555', linewidths=0.2))
    ax.add_collection(PolyCollection([np.array(b['p']).reshape(-1, 2) for b in out_b if b.get('infill')],
                                     facecolors='#d98a5b', edgecolors='#7a3d1c', linewidths=0.3))
    lines = [np.array(r['p']).reshape(-1, 3)[:, [0, 2]] for r in roads]
    ax.add_collection(LineCollection(lines, colors='#555', linewidths=[max(0.6, r['w'] / 8) for r in roads]))
    ax.plot(xs, zs, color='#d02020', lw=2.2)
    ax.plot(xs[elevated], zs[elevated], '.', color='#ff9000', ms=2)
    ax.scatter([j['x'] for j in junctions], [j['z'] for j in junctions], s=5, c='#1050c0', zorder=5)
    for tw in towers:
        ax.plot(tw['x'], tw['z'], '^', color='k', ms=9)
    for j in jumps:
        i = int(np.argmin(np.abs(cum - j['s'])))
        ax.annotate(j['name'], (xs[i], zs[i]), fontsize=9, color='#800000', xytext=(6, 6), textcoords='offset points')
    ax.plot(*csamp.T, '.', color='#2060a0', ms=0.8)
    ax.set_xlim(minx, maxx)
    ax.set_ylim(minz, maxz)
    ax.set_aspect('equal')
    ax.set_title('Busan slice v2: course (red), elevated (orange), network (grey), buildings (grey), infill (orange boxes), junctions (blue)')
    fig.savefig(PLAN_PNG, bbox_inches='tight')
    log(f'PLAN {PLAN_PNG}')
    log(f'WROTE ground={cols}x{rows} buildings={len(out_b)} roads={len(roads)} route points={n_pts}')


if __name__ == '__main__':
    main()
