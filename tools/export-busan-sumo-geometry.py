"""Turns build/busan-sumo/busan.net.xml into BusanSumoGeometry.json for the Unity builder: road surface (lanes and junction
areas), sidewalks (raised 0.15 m), kerb lines, outer skirts, road paint (lane lines, centre lines, stop lines, zebra
crossings) and traffic signals (head positions, controlled links, programs). Meshes are already split into 500 m chunks.

Coordinates: SUMO (x, y, z) = world (x, z, height); the JSON is written in Unity order (x, height, z).
Run with the venv that has shapely and mapbox_earcut:  <venv>/Scripts/python tools/export-busan-sumo-geometry.py"""
import collections
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import mapbox_earcut
import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely import make_valid
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import linemerge, substring, unary_union
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / 'build/busan-sumo/busan.net.xml'
OUT = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanSumoGeometry.json'
GROUND = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanSliceGround.json'
ROUTE = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanSliceRoute.json'
CLOSED = ROOT / 'tools/busan-closed-roads.json'   # junctions and edges taken out of the drivable area (see the note in the file)
SHORT_LANE = 2.0      # lanes shorter than this are connectors between two nodes: paved as part of the junction, not as a strip
CHUNK = 500.0
APRON = 8.0           # back-street asphalt beyond the carriageway edge, toward and between the buildings (paved wall to wall)
FRONT_W = 6.0         # sidewalk paving beyond the sidewalk lane, up to the shop fronts
KERB = 0.15
LINE = 0.075          # half width of a 0.15 m line
EPS_LIFT = 0.025      # paint above the road


def pts(s):
    return [tuple(float(v) for v in p.split(',')) for p in s.split()]


def polys_of(geom, min_area=0.3):
    if geom.is_empty:
        return []
    if geom.geom_type == 'Polygon':
        return [geom] if geom.area >= min_area else []
    out = []
    for g in getattr(geom, 'geoms', []):
        out.extend(polys_of(g, min_area))
    return out


def lines_of(geom):
    if geom.is_empty:
        return []
    if geom.geom_type == 'LineString':
        return [geom]
    if geom.geom_type in ('MultiLineString', 'GeometryCollection'):
        out = []
        for g in geom.geoms:
            out.extend(lines_of(g))
        return out
    return []


def densify(coords, step):
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        d = math.dist(a[:2], b[:2])
        n = max(1, int(math.ceil(d / step)))
        for k in range(1, n + 1):
            t = k / n
            out.append(tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a))))
    return out


class Chunks:
    """Vertices and triangles per (category, material, 500 m chunk)."""

    def __init__(self):
        self.m = {}
        self.rec = collections.defaultdict(list)   # per category: (x, z, height without lift) of the emitted surface outlines
        self.dropped = collections.Counter()       # paving triangles left out because they stood up between two levels

    def add(self, cat, mat, verts, tris, drop_steep=False):
        # drop zero-area triangles (repeated outline points)
        keep = []
        paving = drop_steep or cat in ('Frontage', 'Apron', 'Sidewalk')
        for k in range(0, len(tris), 3):
            a, b, c = verts[tris[k]], verts[tris[k + 1]], verts[tris[k + 2]]
            plan2 = abs((b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0]))
            if plan2 <= 1e-4:
                continue
            if paving and max(a[1], b[1], c[1]) - min(a[1], b[1], c[1]) > 0.6:
                # paving stretched between two road levels (a ramp beside a street) stood up as a tilted slab: left out, the
                # ground shows there instead. Slope = horizontal part of the normal over its vertical part.
                ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
                if math.hypot(uy * vz - uz * vy, ux * vy - uy * vx) > 0.45 * plan2:
                    self.dropped[cat] += 1
                    continue
            keep += tris[k:k + 3]
        tris = keep
        if not len(tris):
            return
        cx = sum(v[0] for v in verts) / len(verts)
        cz = sum(v[2] for v in verts) / len(verts)
        key = (cat, mat, int(math.floor(cx / CHUNK)), int(math.floor(cz / CHUNK)))
        m = self.m.setdefault(key, ([], []))
        base = len(m[0]) // 3
        for v in verts:
            m[0].extend((round(v[0], 3), round(v[1], 3), round(v[2], 3)))
        m[1].extend(int(base + i) for i in tris)

    def strip(self, cat, mat, left, right):
        """left/right: lists of world (x, y, z), same length; quads between them facing up."""
        verts = list(left) + list(right)
        n = len(left)
        tris = []
        for i in range(n - 1):
            a, b, c, d = i, n + i, n + i + 1, i + 1
            tris += [a, d, c, a, c, b]   # clockwise seen from above (Unity front face)
        self.add(cat, mat, verts, tris)

    def polygon(self, cat, mat, poly, z_of, lift=0.0, step=3.0, drop_steep=False):
        ext = densify(list(poly.exterior.coords)[:-1] + [poly.exterior.coords[0]], step)[:-1]
        rings = [ext]
        for hole in poly.interiors:
            rings.append(densify(list(hole.coords)[:-1] + [hole.coords[0]], step)[:-1])
        flat, ends = [], []
        for r in rings:
            flat.extend(r)
            ends.append(len(flat))
        if len(flat) < 3:
            return
        arr = np.array([(p[0], p[1]) for p in flat], dtype=np.float64)
        idx = mapbox_earcut.triangulate_float64(arr, np.array(ends, dtype=np.uint32))
        zs = z_of(arr)
        self.rec['Roads' if cat == 'RoadsOuter' else cat].extend((p[0], p[1], float(zz)) for p, zz in zip(flat, zs))
        verts = [(p[0], float(zz) + lift, p[1]) for p, zz in zip(flat, zs)]
        tris = []
        for k in range(0, len(idx), 3):
            a, b, c = int(idx[k]), int(idx[k + 1]), int(idx[k + 2])
            # Unity front face is clockwise seen from above (+y). In (x, z) plan with z "up the page" clockwise = negative signed area.
            ax, az = arr[a]; bx, bz = arr[b]; cx, cz = arr[c]
            if (bx - ax) * (cz - az) - (bz - az) * (cx - ax) > 0:
                tris += [a, c, b]
            else:
                tris += [a, b, c]
        self.add(cat, mat, verts, tris, drop_steep)

    def json(self):
        out = []
        for (cat, mat, cx, cz), (v, t) in sorted(self.m.items()):
            out.append({'cat': cat, 'mat': mat, 'cx': cx, 'cz': cz, 'v': v, 't': t})
        return out


def tidy_shape(sh, min_seg=0.5):
    """A lane polyline without netconvert's end hooks and with its hairpin corners chamfered.
    188 of 2829 lanes have a segment shorter than 0.3 m and 53 turn more than 90 degrees at one vertex (e2103_0 ends in two
    segments of 0.15 m and 0.2 m that turn 160 and 113 degrees). The mitred offset at such a vertex points along the road instead
    of across it, so the 23 m strip before it was skewed off its lane and left a slot in the middle of the street."""
    out = [sh[0]]
    for p in sh[1:-1]:
        if math.dist(p[:2], out[-1][:2]) >= min_seg:
            out.append(p)
    while len(out) > 1 and math.dist(sh[-1][:2], out[-1][:2]) < min_seg:
        out.pop()
    out.append(sh[-1])
    res = [out[0]]
    for a, p, b in zip(out, out[1:], out[2:]):
        ax, ay, bx, by = p[0] - a[0], p[1] - a[1], b[0] - p[0], b[1] - p[1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if la > 1e-6 and lb > 1e-6 and (ax * bx + ay * by) / (la * lb) < 0.17:   # a turn of more than about 80 degrees
            d = min(1.0, la / 3, lb / 3)
            res.append(tuple(p[i] + (a[i] - p[i]) * d / la for i in range(3)))
            res.append(tuple(p[i] + (b[i] - p[i]) * d / lb for i in range(3)))
        else:
            res.append(p)
    res.append(out[-1])
    return res


def limit_grade(sh, g=0.18):
    """Heights along a lane with no step steeper than g. 43 lanes have a segment steeper than 20% (e1457 rises several metres
    within half a metre, where the net builder stitched two roads of different heights): the car, which snaps to the surface,
    dropped there. Each height becomes the mean of its g-Lipschitz upper and lower envelopes, so a lane that is already gentle
    is unchanged and a cliff is spread over the lane on both sides of it. Both END heights are kept (a linear correction along
    the lane): the junctions take their heights from the lane ends and from their own turn lanes, and a first version that let
    the ends move opened new steps at 20 junctions."""
    s = [0.0]
    for a, b in zip(sh, sh[1:]):
        s.append(s[-1] + math.dist(a[:2], b[:2]))
    z = [p[2] for p in sh]
    n = len(sh)
    sm = []
    for i in range(n):
        up = min(z[j] + g * abs(s[i] - s[j]) for j in range(n))
        lo = max(z[j] - g * abs(s[i] - s[j]) for j in range(n))
        sm.append((up + lo) / 2)
    d0, d1, total = z[0] - sm[0], z[-1] - sm[-1], s[-1] or 1.0
    return [(sh[i][0], sh[i][1], sm[i] + d0 + (d1 - d0) * s[i] / total) for i in range(n)]


def offset_polyline(shape, off):
    """shape: list of (x, z, y); off > 0 to the right of travel. Mitred, limited."""
    n = len(shape)
    out = []
    for i in range(n):
        p = shape[i]
        if i == 0:
            dx, dz = shape[1][0] - p[0], shape[1][1] - p[1]
            nx, nz = dz, -dx
            L = math.hypot(nx, nz) or 1
            nx, nz = nx / L, nz / L
            m = 1.0
        elif i == n - 1:
            dx, dz = p[0] - shape[i - 1][0], p[1] - shape[i - 1][1]
            nx, nz = dz, -dx
            L = math.hypot(nx, nz) or 1
            nx, nz = nx / L, nz / L
            m = 1.0
        else:
            ax, az = p[0] - shape[i - 1][0], p[1] - shape[i - 1][1]
            bx, bz = shape[i + 1][0] - p[0], shape[i + 1][1] - p[1]
            la, lb = math.hypot(ax, az) or 1, math.hypot(bx, bz) or 1
            n1 = (az / la, -ax / la)
            n2 = (bz / lb, -bx / lb)
            nx, nz = n1[0] + n2[0], n1[1] + n2[1]
            L = math.hypot(nx, nz) or 1
            nx, nz = nx / L, nz / L
            cosh = nx * n1[0] + nz * n1[1]
            m = 1.0 / max(cosh, 0.5)
        out.append((p[0] + nx * off * m, p[1] + nz * off * m, p[2]))
    return out


def main():
    tree = ET.parse(NET).getroot()
    loc = tree.find('location')
    assert loc is None or loc.get('netOffset') in ('0.00,0.00', '0,0', None), 'network was shifted: ' + loc.get('netOffset')

    edges, lanes_of, ped_lanes, crossings, walks = {}, {}, [], [], []
    drive_paths = []   # vehicle paths through junctions (internal lanes): always paved, never covered by a walking area
    drive_lines = []   # their centre lines
    drive_owner = []   # the junction each path belongs to
    drive_lines3 = []  # the centre lines with their heights
    internal_shapes = {}   # internal lane id -> shape (for the left-turn guide lines)
    jsamp =collections.defaultdict(list)   # junction id -> (x, z, height) of its own lanes: turn lanes and the ends of its arms
    for e in tree.findall('edge'):
        f = e.get('function')
        ls = []
        for l in e.findall('lane'):
            sh = pts(l.get('shape'))
            sh = [(p[0], p[1], p[2] if len(p) > 2 else 0.0) for p in sh]
            if f is None and len(sh) >= 2:
                sh = limit_grade(tidy_shape(sh))
            if f == 'internal' and l.get('allow') != 'pedestrian' and len(sh) >= 2:
                internal_shapes[l.get('id')] = sh
            ls.append({'id': l.get('id'), 'index': int(l.get('index')), 'w': float(l.get('width', 3.2)), 'shape': sh,
                       'ped': l.get('allow') == 'pedestrian'})
        if f == 'internal':
            owner = e.get('id')[1:].rsplit('_', 1)[0]
            for l in ls:
                if not l['ped'] and len(l['shape']) >= 2:
                    jsamp[owner].extend(densify(l['shape'], 1.0))
                    # the car's track only (lane width - 0.8 m): the full lane width ate the sidewalk corners of every turn
                    line = LineString([(p[0], p[1]) for p in l['shape']])
                    drive_lines.append(line)
                    drive_paths.append(line.buffer(max(1.0, l['w'] / 2 - 0.4), cap_style='flat', quad_segs=2))
                    drive_owner.append(owner)
                    drive_lines3.append(LineString(l['shape']))
        if f == 'crossing':
            crossings.extend(ls)
        elif f == 'walkingarea':
            walks.extend(ls)
        elif f is None:
            edges[e.get('id')] = {'from': e.get('from'), 'to': e.get('to'), 'lanes': sorted(ls, key=lambda q: q['index']),
                                  'prio': int(e.get('priority', 4))}
    junctions = {}
    for j in tree.findall('junction'):
        if j.get('type') == 'internal' or (not j.get('shape') and j.get('type') != 'dead_end'):
            continue
        junctions[j.get('id')] = {'type': j.get('type'), 'x': float(j.get('x')), 'y': float(j.get('y')), 'z': float(j.get('z', 0)),
                                  'shape': pts(j.get('shape')) if j.get('shape') else []}
    programs = []
    prog_index = {}
    for t in tree.findall('tlLogic'):
        prog_index[t.get('id')] = len(programs)
        ph = t.findall('phase')
        programs.append({'id': t.get('id'), 'offset': float(t.get('offset', 0)), 'dur': [float(p.get('duration')) for p in ph],
                         'state': [p.get('state') for p in ph]})
    links = collections.defaultdict(list)   # incoming edge -> [(tl, linkIndex, dir)]
    for c in tree.findall('connection'):
        if c.get('tl') and c.get('from') in edges:
            links[c.get('from')].append((c.get('tl'), int(c.get('linkIndex')), c.get('dir')))

    # ---------- height field from vehicle lanes ----------
    samples = []
    for e in edges.values():
        for l in e['lanes']:
            if l['ped']:
                continue
            for p in densify(l['shape'], 2.0):
                samples.append(p)
    S = np.array(samples)
    kd = cKDTree(S[:, :2])

    def z_many(xy):
        """Inverse-distance height from the 8 nearest lane samples, using only samples within 1 m of the nearest one's height
        (an overpass nearby must not pull a road up)."""
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        d, i = kd.query(xy, k=min(8, len(S)))
        d, i = np.atleast_2d(d), np.atleast_2d(i)
        z = S[i, 2]
        ok = (np.abs(z - z[:, :1]) <= 1.0) & (d <= 25.0)
        ok[:, 0] = True
        w = np.where(ok, 1.0 / (d * d + 0.25), 0.0)
        return (w * z).sum(axis=1) / w.sum(axis=1)

    def z_of(x, y):
        return float(z_many((x, y))[0])

    # ---------- height per junction: only that junction's own lanes ----------
    # z_many takes the nearest lane of ANY road. Where a ramp runs beside a surface road, or a road passes over a junction, the
    # junction surface landed on the other road's level (off by more than 1.2 m at 20 main junctions, up to 3.65 m) and the car,
    # which follows the nearest surface within 1.2 m, dropped or stopped. Every surface that belongs to a junction now takes its
    # height from that junction's turn lanes and the ends of its own arms.
    for e in edges.values():
        for l in e['lanes']:
            sh = l['shape']
            if len(sh) < 2:
                continue
            if LineString([(p[0], p[1]) for p in sh]).length < SHORT_LANE:
                continue   # a connector a few centimetres long between two nodes: its heights are not a road's (see the lanes)
            for jid, k in ((e['to'], -1), (e['from'], 0)):
                c = sh[k]
                a = offset_polyline(sh, l['w'] / 2)[k]
                b = offset_polyline(sh, -l['w'] / 2)[k]
                jsamp[jid] += [c, (a[0], a[1], c[2]), (b[0], b[1], c[2])]
    # Junctions whose outlines overlap on one level (three signal junctions lie over each other on the course at 마린시티, 0.3 m
    # apart in height): their surfaces overlapped at different heights and the car hopped between them. Such junctions share one
    # height field, built from all their samples.
    j_outline = {jid: make_valid(Polygon([(p[0], p[1]) for p in j['shape']])) for jid, j in junctions.items() if len(j['shape']) >= 3}
    j_root = {jid: jid for jid in junctions}

    def root_of(jid):
        while j_root.get(jid, jid) != jid:
            jid = j_root[jid]
        return jid
    o_ids = list(j_outline)
    o_tree = shapely.STRtree([j_outline[i] for i in o_ids])
    for a_i, b_i in zip(*o_tree.query([j_outline[i] for i in o_ids], predicate='intersects')):
        ja, jb = o_ids[a_i], o_ids[b_i]
        if ja >= jb or abs(junctions[ja]['z'] - junctions[jb]['z']) > 0.45 or j_outline[ja].intersection(j_outline[jb]).area < 1.0:
            continue   # (with 1.0 m, junctions half a metre apart were merged and their arm ends no longer met the surface)
        ra, rb = root_of(ja), root_of(jb)
        if ra != rb:
            j_root[max(ra, rb)] = min(ra, rb)
    # Two nodes joined by a connector lane shorter than SHORT_LANE are one junction as well, whatever their heights: e1457 is
    # 0.1 m long and drops 1.19 m (the net builder stitched a slip road to a lower street there). With one height field over both
    # nodes the drop becomes a ramp across the junction instead of a wall.
    for e in edges.values():
        veh = [l for l in e['lanes'] if not l['ped'] and len(l['shape']) >= 2]
        if veh and e['from'] in junctions and e['to'] in junctions and LineString([(p[0], p[1]) for p in veh[0]['shape']]).length < SHORT_LANE:
            ra, rb = root_of(e['from']), root_of(e['to'])
            if ra != rb:
                j_root[max(ra, rb)] = min(ra, rb)
    j_group = collections.defaultdict(list)
    for jid in junctions:
        j_group[root_of(jid)].append(jid)
    merged_groups = 0
    for root, members in j_group.items():
        if len(members) > 1:
            merged_groups += 1
            merged = [p for m in members for p in jsamp.get(m, [])]
            for m in members:
                jsamp[m] = merged
    j_fields = {}
    j_range = {}

    def zj(jid):
        """Height function of one junction (inverse-distance over its own lane samples)."""
        f = j_fields.get(jid)
        if f is None:
            own = jsamp.get(jid)
            if not own:
                f = z_near_junction
            else:
                A = np.array(own, dtype=np.float64)
                t, zz, k = cKDTree(A[:, :2]), A[:, 2].copy(), min(6, len(A))
                j_range[jid] = float(zz.max() - zz.min())

                def f(xy, t=t, zz=zz, k=k):
                    xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
                    d, i = t.query(xy, k=k)
                    d, i = d.reshape(len(xy), -1), i.reshape(len(xy), -1)
                    w = 1.0 / (d * d + 0.25)
                    return (w * zz[i]).sum(axis=1) / w.sum(axis=1)
            j_fields[jid] = f
        return f

    # pieces whose junction is not known when they are emitted (merged walking areas, opened alley mouths, vehicle path patches):
    # each vertex belongs to the junction of its nearest junction sample
    j_ids = sorted(j for j in jsamp if jsamp[j] and root_of(j) == j)   # one entry per group of overlapping junctions
    JS =np.array([p for jid in j_ids for p in jsamp[jid]], dtype=np.float64)
    JO = np.array([n for n, jid in enumerate(j_ids) for _ in jsamp[jid]], dtype=np.int64)
    jkd = cKDTree(JS[:, :2])

    def z_near_junction(xy):
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        d, i = jkd.query(xy, k=min(8, len(JS)))
        d, i = d.reshape(len(xy), -1), i.reshape(len(xy), -1)
        own = JO[i]
        w = np.where(own == own[:, :1], 1.0 / (d * d + 0.25), 0.0)
        z = (w * JS[i, 2]).sum(axis=1) / w.sum(axis=1)
        far = d[:, 0] > 30.0
        if far.any():
            z[far] = z_many(xy[far])
        return z

    def grid_cells(poly, size=3.0):
        """The polygon cut into grid squares, so a sloping junction follows its height field instead of spanning it with a few
        large triangles. Neighbouring cells share whole edges (no densifying), so no cracks open between them."""
        minx, miny, maxx, maxy = poly.bounds
        gx = np.arange(math.floor(minx / size), math.floor(maxx / size) + 1)
        gy = np.arange(math.floor(miny / size), math.floor(maxy / size) + 1)
        X, Y = np.meshgrid(gx, gy)
        X, Y = X.ravel() * size, Y.ravel() * size
        out = []
        for g in shapely.intersection(poly, shapely.box(X, Y, X + size, Y + size)):
            out.extend(polys_of(g, 1e-4))
        return out

    ch = Chunks()
    road_polys, side_polys = [], []
    junction_polys = []   # road pieces that belong to junctions (surfaces and opened alley mouths), not lane strips
    lane_items = []       # (plan outline, 3D centre line) of every vehicle lane strip
    closed_junctions = set()   # back-street junctions cut through by a main road on another level
    pending_strips = []        # vehicle lane strips, emitted once the closed junctions are known
    short_pieces = []          # (edge id, footprint) of connector lanes shorter than SHORT_LANE
    closed_file = json.loads(CLOSED.read_text(encoding='utf-8')) if CLOSED.exists() else {}
    CLOSED_J, CLOSED_E = set(closed_file.get('junctions', [])), set(closed_file.get('edges', []))

    def surface_field(cat):
        """Heights of the surfaces of one category as emitted so far (their outlines, every 2 m), not z_many: what is built
        beside or between them then sits exactly on them."""
        if not ch.rec[cat]:
            return z_many
        P = np.array(ch.rec[cat], dtype=np.float64)
        tree_, hz = cKDTree(P[:, :2]), P[:, 2].copy()

        def f(xy):
            xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
            d, i = tree_.query(xy, k=min(4, len(P)))
            d, i = d.reshape(len(xy), -1), i.reshape(len(xy), -1)
            z = hz[i]
            w = np.where(np.abs(z - z[:, :1]) <= 1.0, 1.0 / (d * d + 0.05), 0.0)   # another level nearby must not pull it
            return (w * z).sum(axis=1) / w.sum(axis=1)
        return f

    # ---------- lanes ----------
    stats = collections.Counter()
    for eid, e in edges.items():
        for l in e['lanes']:
            sh = l['shape']
            if len(sh) < 2:
                continue
            half = l['w'] / 2
            plan = LineString([(p[0], p[1]) for p in sh])
            if l['ped']:
                left = offset_polyline(sh, -half)
                right = offset_polyline(sh, half)
                ch.strip('Sidewalk', 'sidewalk', [(p[0], p[2] + KERB, p[1]) for p in left], [(p[0], p[2] + KERB, p[1]) for p in right])
                ch.rec['Sidewalk'] += densify(left, 2.0) + densify(right, 2.0)
                side_polys.append(plan.buffer(half, cap_style='flat', join_style='mitre'))
                stats['sidewalkLanes'] += 1
            elif plan.length < SHORT_LANE:
                # A connector a few centimetres long between two nodes (e1504 is 0.2 m long and lies 0.4 m below the junction
                # around it; 38 such lanes rise more than 20%). As a strip at its own height it was a step in the road: its
                # footprint is paved with the junction's heights instead.
                short_pieces.append((eid, plan.buffer(half, cap_style='flat', join_style='mitre').buffer(0.4, join_style='mitre')))
                stats['shortLanesPavedAsJunction'] += 1
            else:
                # the two directions of a road are separate SUMO lane polylines whose shared edge wanders by up to ~0.2 m on curves:
                # an overlap keeps the collider free of hairline cracks (the car's ground rays fell through them)
                # both ends pushed 0.4 m into the junction area as well, so lane and junction pieces overlap instead of touching
                (x0, y0, z0), (x1, y1, _z1) = sh[0], sh[1]
                L0 = math.hypot(x1 - x0, y1 - y0) or 1
                (xa, ya, _za), (xb, yb, zb) = sh[-2], sh[-1]
                L1 = math.hypot(xb - xa, yb - ya) or 1
                sh = [(x0 - (x1 - x0) / L0 * 0.4, y0 - (y1 - y0) / L0 * 0.4, z0)] + list(sh) + [(xb + (xb - xa) / L1 * 0.4, yb + (yb - ya) / L1 * 0.4, zb)]
                road_polys.append(plan.buffer(half, cap_style='flat', join_style='mitre'))
                pending_strips.append((eid, e['prio'], sh, half, len(lane_items)))
                lane_items.append((road_polys[-1], LineString(l['shape']), e['prio'], eid))
                stats['roadLanes'] += 1

    # ---------- lane strips of another level under or beside a junction piece ----------
    lane_tree = shapely.STRtree([it[0] for it in lane_items])
    j_class = collections.defaultdict(int)   # junction -> highest priority of its vehicle roads (4 and lower: back streets)
    for e in edges.values():
        if any(not l['ped'] for l in e['lanes']):
            for jid in (e['from'], e['to']):
                j_class[jid] = max(j_class[jid], e['prio'])

    path_tree = shapely.STRtree(drive_paths) if drive_paths else None

    def z_on(centre, x, y):
        return centre.interpolate(centre.project(Point(x, y))).z

    def passes_over(overlap, centre, own_z):
        """True when the lane or path is more than 1.2 m above the piece everywhere they overlap (a bridge over it)."""
        probe = [overlap.representative_point().coords[0]]
        for g in polys_of(overlap, 0.0):
            probe += list(g.exterior.coords)[:12]
        zs = own_z(np.array([(p[0], p[1]) for p in probe]))
        return all(z_on(centre, p[0], p[1]) - float(zz) > 1.2 for p, zz in zip(probe, zs))

    def lanes_against(piece, own_z, owner):
        """Lane strips that overlap a junction piece in plan: (those on its level, footprints to cut out of the piece).
        A piece of a main-road junction keeps a lane of another level stacked over or under it (an overpass). A piece of a
        back-street junction gives way to every main-road lane and main-road turn it overlaps, unless that road passes more than
        1.2 m above it (the alley under a bridge). Left overlapping, a flat back-street junction 1.8 m above a descending main
        road took the car with it: the follower picks the surface nearest its height, rode the flat one and fell off its end."""
        alley = j_class.get(owner, 0) <= 4
        same, cut = [], []
        for i in lane_tree.query(piece, predicate='intersects'):
            lp, centre, prio, _eid = lane_items[i]
            overlap = piece.intersection(lp)
            if overlap.is_empty or overlap.area < 0.01:
                continue
            if alley and prio >= 5:
                if passes_over(overlap, centre, own_z):
                    stats['piecesStackedOnAnotherLevel'] += 1
                else:
                    cut.append(lp.buffer(0.3, join_style='mitre'))
                continue
            q = overlap.representative_point()
            if abs(z_on(centre, q.x, q.y) - float(own_z((q.x, q.y))[0])) <= 1.2:
                same.append(lp)
            else:
                stats['piecesStackedOnAnotherLevel'] += 1
        if alley and path_tree is not None:
            for i in path_tree.query(piece, predicate='intersects'):
                if j_class.get(drive_owner[i], 0) < 5:
                    continue
                overlap = piece.intersection(drive_paths[i])
                if overlap.is_empty or overlap.area < 0.01:
                    continue
                if not passes_over(overlap, drive_lines3[i], own_z):
                    cut.append(drive_paths[i].buffer(0.3))
        return same, cut

    # ---------- walking areas, then junction surfaces minus walking areas ----------
    # walking areas of a folded junction outline cut thin pavement slivers across the carriageway (and the road under them
    # was removed): those are dropped, and so is any walking area thinner than 0.7 m
    folded = {jid for jid, j in junctions.items() if len(j['shape']) >= 3 and not Polygon([(p[0], p[1]) for p in j['shape']]).is_valid}
    walk_polys = []
    for w in walks:
        if len(w['shape']) < 3:
            continue
        owner = w['id'][1:].rsplit('_w', 1)[0]
        if owner in folded:
            stats['walkingAreasOfFoldedJunctions'] += 1
            continue
        g = make_valid(Polygon([(p[0], p[1]) for p in w['shape']]))
        for p in polys_of(g, 0.2):
            if 2 * p.area / max(p.length, 1e-6) < 0.7:
                stats['walkingSlivers'] += 1
                continue
            walk_polys.append(p)
    # a walking area of an odd junction can cover the vehicle paths through it (a triangle junction on the course lost its whole
    # surface this way and the frontage filled the hole). Only a walking area that a vehicle's centre line crosses for more than
    # 2 m is cut (by the car tracks); corner areas a turn merely brushes stay whole. Pieces left thinner than 0.7 m are dropped.
    DRIVE = unary_union(drive_paths) if drive_paths else Polygon()
    cut_scraps = []
    side_lane_area = unary_union(side_polys) if side_polys else Polygon()   # sidewalk lanes (the walking areas join them)
    if drive_lines and walk_polys:
        line_tree = shapely.STRtree(drive_lines)
        cut_polys = []
        for p in walk_polys:
            idx = line_tree.query(p.buffer(2.0))
            crossing_len = sum(p.intersection(drive_lines[i]).length for i in idx)
            near_paths = unary_union([drive_paths[i] for i in idx]) if len(idx) else Polygon()
            overlap = p.intersection(near_paths).area if not near_paths.is_empty else 0.0
            # cut when a car's centre line crosses it (> 2 m) or its track overlaps it (> 1 m2: a kerb inside a lane left asphalt
            # strips between the walking area and the frontage at course junctions)
            # (the overlap limit was 1 m2: a corner the turn brushed stayed whole, and on the course at 마린시티 a turn that starts
            # beside the kerb had sidewalk 0.8 m from its centre line. Any overlap with a car track is cut now.)
            if crossing_len <= 2.0 and overlap <= 0.02:
                cut_polys.append(p)
                continue
            stats['walkingAreasOnVehiclePaths'] += 1
            rest = p.difference(near_paths)
            stats['walkingAreaM2CutForVehiclePaths'] += int(p.area - rest.area)
            for q in polys_of(rest, 0.05):
                # a piece cut off from every sidewalk is a raised island in the carriageway (the lap bot stalled on two): road
                attached = side_lane_area.is_empty or q.distance(side_lane_area) < 0.3
                if q.area >= 1.0 and 2 * q.area / max(q.length, 1e-6) >= 0.7 and attached:
                    cut_polys.append(q)
                else:
                    cut_scraps.append(q)   # beside a car track: becomes carriageway, never a hole
                    stats['walkingSliversAfterCut'] += 1
        walk_polys = cut_polys
    walk_union = unary_union(walk_polys) if walk_polys else Polygon()
    # SUMO carries a main road's sidewalk across the mouth of every road without sidewalks (alleys, driveways): the driver met
    # a raised pavement at 1210 of 1564 alley ends. The mouth (the alley's width + 0.5 m each side, 6 m into the junction) is
    # cut out of the sidewalk and becomes carriageway, so the alley opens onto the road like a Korean alley entrance.
    carves = []
    for eid, e in edges.items():
        if any(l['ped'] for l in e['lanes']):
            continue
        veh = [l for l in e['lanes'] if not l['ped'] and len(l['shape']) >= 2]
        if not veh:
            continue
        width = sum(l['w'] for l in veh)
        twin = eid[:-1] if eid.endswith('r') else eid + 'r'
        two_way = twin in edges
        for end in (0, -1):
            right = offset_polyline(veh[0]['shape'], veh[0]['w'] / 2)[end]
            left = offset_polyline(veh[-1]['shape'], -veh[-1]['w'] / 2)[end]
            sh = veh[0]['shape']
            p, q = (sh[-1], sh[-2]) if end == -1 else (sh[0], sh[1])
            dx, dz = p[0] - q[0], p[1] - q[1]
            L = math.hypot(dx, dz) or 1
            ux, uz = dx / L, dz / L   # out of the edge, into the junction
            # centre of the whole road: a two-way road's centre line is this edge's left edge (the twin lies beyond it)
            cx, cz = (left[0], left[1]) if two_way else ((left[0] + right[0]) / 2, (left[1] + right[1]) / 2)
            half = width + 0.5 if two_way else width / 2 + 0.5
            line = LineString([(cx - ux * 0.5, cz - uz * 0.5), (cx + ux * 6.0, cz + uz * 6.0)])
            carves.append(line.buffer(half, cap_style='flat'))
    if carves and not walk_union.is_empty:
        carve_union = unary_union(carves)
        opened = walk_union.intersection(carve_union)
        walk_union = walk_union.difference(carve_union)
        for p in polys_of(opened, 0.3):
            ch.polygon('Roads', 'road', p, z_near_junction, 0.0, 2.0)
            road_polys.append(p)
            junction_polys.append((p, None, z_near_junction))
            stats['alleyMouthsOpenedPieces'] += 1
    for p in polys_of(walk_union, 0.2):
        ch.polygon('Sidewalk', 'sidewalk', p, z_near_junction, KERB, 2.0)
        side_polys.append(p)
        stats['walkingAreas'] += 1
    # spatial index of the walking-area pieces: each junction is cut only by the pieces near it (buffering the whole union once per
    # junction took over 10 minutes)
    walk_pieces = polys_of(walk_union, 0.0) if not walk_union.is_empty else []
    walk_tree = shapely.STRtree(walk_pieces) if walk_pieces else None
    invalid = 0
    for jid, j in junctions.items():
        dead_end = j['type'] == 'dead_end'
        if len(j['shape']) < 3 and not dead_end:
            continue
        poly = Polygon([(p[0], p[1]) for p in j['shape']]) if len(j['shape']) >= 3 else Polygon()
        if dead_end:
            # the end of a cul-de-sac is paved as a round bulb 3 m around its node: the U-turn there ran over the corners
            # between the turn patch and the lane ends (61 places with no surface beside the turn)
            poly = unary_union(polys_of(make_valid(poly), 0.0) + [Point(j['x'], j['y']).buffer(3.0, quad_segs=4)])
            stats['deadEndBulbs'] += 1
        elif not poly.is_valid:
            # netconvert sometimes folds a junction outline over itself (190 of ~940): the valid pieces leave holes in the middle,
            # so the surface becomes the hull of the arm ends (lane end corners) joined with those pieces
            invalid += 1
            corners = []
            for e in edges.values():
                for l in e['lanes']:
                    if l['ped'] or len(l['shape']) < 2:
                        continue
                    if e['to'] == jid:
                        a, b = l['shape'][-2], l['shape'][-1]
                    elif e['from'] == jid:
                        a, b = l['shape'][1], l['shape'][0]
                    else:
                        continue
                    dx, dz = b[0] - a[0], b[1] - a[1]
                    L = math.hypot(dx, dz) or 1
                    nx, nz = dz / L * l['w'] / 2, -dx / L * l['w'] / 2
                    corners += [(b[0] + nx, b[1] + nz), (b[0] - nx, b[1] - nz)]
            pieces = make_valid(poly)
            if len(corners) >= 3:
                hull = Polygon(corners).convex_hull if len(corners) >= 3 else Polygon()
                poly = unary_union([hull] + polys_of(pieces, 0.5))
            else:
                poly = pieces
        near = [walk_pieces[i] for i in walk_tree.query(poly.buffer(0.5))] if walk_tree is not None else []
        surface = poly.difference(unary_union(near).buffer(0.02)) if near else poly
        own_z = zj(jid)
        _same, cut = lanes_against(surface, own_z, jid)
        if cut:
            cut = unary_union(cut)
            surface = surface.difference(cut)
            stats['junctionSurfacesCutByLanesOfAnotherLevel'] += 1
            # a back-street junction that lost the ground under its own turns cannot be driven through: its arms are closed off
            if any(line.intersects(cut) for line, owner in zip(drive_lines, drive_owner) if owner == jid):
                closed_junctions.add(jid)
        sloping = j_range.get(jid, 0.0) > 0.12
        stats['junctionsGridded'] += int(sloping)
        cat_j = 'RoadsOuter' if jid in closed_junctions or jid in CLOSED_J else 'Roads'
        for p in polys_of(surface, 0.3):
            if sloping:
                for cell in grid_cells(p):
                    ch.polygon(cat_j, 'road', cell, own_z, 0.0, 1e9)
            else:
                ch.polygon(cat_j, 'road', p, own_z, 0.0, 2.5)
            road_polys.append(p)
            junction_polys.append((p, jid, own_z))
            stats['junctionPieces'] += 1
    stats['junctionsRepaired'] = invalid

    # ---------- the drivable area ----------
    # Everything is built and drawn, but only the 'Roads' category gets a collider in Unity. A junction listed in
    # tools/busan-closed-roads.json (places the whole-network audit still faults) or cut through by a main road on another level is
    # closed, and so is every edge that is listed or has a closed junction at either end: their surfaces go to 'RoadsOuter', and a
    # barrier with cones stands where such an edge leaves an open junction.
    closed_all = closed_junctions | CLOSED_J

    def edge_open(eid):
        return eid not in CLOSED_E and edges[eid]['from'] not in closed_all and edges[eid]['to'] not in closed_all
    for eid, piece in short_pieces:
        ch.polygon('Roads' if edge_open(eid) else 'RoadsOuter', 'road', piece, z_near_junction, 0.0, 1.0)
        road_polys.append(piece)
        junction_polys.append((piece, None, z_near_junction))
    # Lane strips. Where a lane of another road lies over this one for some length (a slip road merging beside a trunk road,
    # 0.3 m apart in height: the car hopped between the two strips), the minor lane takes the major lane's height on the side
    # where they overlap.
    for eid, prio, sh, half, idx in pending_strips:
        own_poly = lane_items[idx][0]
        twin = eid[:-1] if eid.endswith('r') else eid + 'r'
        dominant = []
        for i in lane_tree.query(own_poly, predicate='intersects'):
            lp, centre, p2, e2 = lane_items[i]
            if e2 == eid or e2 == twin or not (p2 > prio or (p2 == prio and e2 < eid)):
                continue
            if own_poly.intersection(lp).area >= 4.0:
                dominant.append((prep(lp.buffer(0.2)), centre))
        if dominant:
            sh = densify(sh, 3.0)
            stats['laneStripsFittedToAnotherLane'] += 1
        sides = []
        for off in (-(half + 0.15), half + 0.15):
            side = offset_polyline(sh, off)
            if dominant:
                fitted = []
                for x, y, zz in side:
                    for area, centre in dominant:
                        if area.contains(Point(x, y)):
                            z2 = z_on(centre, x, y)
                            if abs(z2 - zz) <= 0.5:   # further apart they are two levels (a ramp leaving the road), left alone
                                zz = z2
                            break
                    fitted.append((x, y, zz))
                side = fitted
            sides.append(side)
        left, right = sides
        ch.strip('Roads' if edge_open(eid) else 'RoadsOuter', 'road', [(p[0], p[2], p[1]) for p in left], [(p[0], p[2], p[1]) for p in right])
        ch.rec['Roads'] += densify(left, 2.0) + densify(right, 2.0)

    R = unary_union([p.buffer(0) for p in road_polys])
    # vehicle paths that leave the junction outline (or were left uncovered) are paved as well, and so are the walking-area
    # scraps the car tracks cut off
    if drive_paths:
        # Built per junction, at that junction's own heights. (Taking each vertex's height from the nearest junction pulled a
        # main-road turn 1.8 m up where it passed a back-street junction on a higher level.) Out of a junction's paths come:
        # its own surface; other junctions' pieces and lane strips that lie on its level (within the car's 1.2 m follow limit);
        # and, for a back-street junction, the main-road footprints from lanes_against(). A main-road piece of another level
        # stays stacked: subtracting everything in plan removed the turn under an overpass lane.
        jp_tree = shapely.STRtree([it[0] for it in junction_polys]) if junction_polys else None
        by_owner = collections.defaultdict(list)
        for path, owner in zip(drive_paths, drive_owner):
            by_owner[owner].append(path)
        for scrap in cut_scraps:
            by_owner[drive_owner[int(path_tree.nearest(scrap))]].append(scrap)
        for owner, parts in by_owner.items():
            own_z = zj(owner)
            g = unary_union(parts)
            if jp_tree is not None:
                covered = []
                for i in jp_tree.query(g, predicate='intersects'):
                    jp, jp_owner, jp_z = junction_polys[i]
                    if jp_owner == owner:
                        covered.append(jp)
                        continue
                    overlap = g.intersection(jp)
                    if overlap.is_empty or overlap.area < 0.01:
                        continue
                    q = overlap.representative_point()
                    if abs(float(jp_z((q.x, q.y))[0]) - float(own_z((q.x, q.y))[0])) <= 1.2:
                        covered.append(jp)
                    else:
                        stats['piecesStackedOnAnotherLevel'] += 1
                if covered:
                    g = g.difference(unary_union([p.buffer(0) for p in covered]).buffer(-0.05))
            for p in polys_of(g, 0.05):
                same, cut = lanes_against(p, own_z, owner)
                if same:
                    p = p.difference(unary_union(same).buffer(-0.05))
                if cut:
                    p = p.difference(unary_union(cut))
                    stats['pathPatchesCutByLanesOfAnotherLevel'] += 1
                for piece in polys_of(p, 0.05):
                    ch.polygon('RoadsOuter' if owner in closed_all else 'Roads', 'road', piece, own_z, 0.0, 2.0)
                    road_polys.append(piece)
                    stats['vehiclePathPatches'] += 1
        R = unary_union([p.buffer(0) for p in road_polys])
    SW = unary_union([p.buffer(0) for p in side_polys])

    # ---------- thin gaps inside the carriageway ----------
    # The two directions of a road are separate lane polylines: on 2 alleys they drift 0.5-1 m apart for 15 m, a main road has a
    # 1.3 m slot between its carriageways, and every dead-end U-turn and many junction corners leave a notch. The car's ground
    # rays fall into all of them. Everything narrower than 1.6 m between road surfaces is paved (a morphological closing), except
    # where a sidewalk stands; where the two sides are on different levels the fill would stand up between them, and those
    # triangles are left out like the steep paving.
    if not R.is_empty:
        closed = R.buffer(0.8, join_style='mitre', mitre_limit=2.0).buffer(-0.8, join_style='mitre', mitre_limit=2.0)
        gaps = closed.difference(R)
        if not SW.is_empty:
            gaps = gaps.difference(SW.buffer(0.05))
        gap_z = surface_field('Roads')
        filled = []
        for p in polys_of(gaps, 0.02):
            ch.polygon('Roads', 'road', p, gap_z, 0.0, 2.0, drop_steep=True)
            road_polys.append(p)
            filled.append(p)
            stats['carriagewayGapsFilled'] += 1
            stats['carriagewayGapM2'] += p.area
        if filled:
            R = unary_union([R] + [p.buffer(0) for p in filled])
        stats['carriagewayGapM2'] = int(stats['carriagewayGapM2'])

    # ---------- frontage: Korean streets are paved from the carriageway to the building walls ----------
    # Behind a sidewalk the pavement simply continues (raised, sidewalk pavers); beside an alley without sidewalk the asphalt
    # continues at road height. Both reach APRON metres out, stay off the sea, and skip bridges and embankments (road more than
    # 1.5 m above the ground grid). The outer edge drops 1.6 m like a retaining wall, so the 20 m ground grid sitting lower on one
    # side of a hillside alley shows a wall instead of a trench.
    G = json.loads(GROUND.read_text(encoding='utf-8'))
    gx0, gz0, gst, gcols, grows = G['x0'], G['z0'], G['step'], G['cols'], G['rows']
    gh = np.array(G['h'], dtype=np.float64).reshape(grows, gcols)
    gcls = np.array(G['c'], dtype=np.int32).reshape(grows, gcols)

    def ground_many(xy):
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        fx = np.clip((xy[:, 0] - gx0) / gst, 0, gcols - 1.001)
        fz = np.clip((xy[:, 1] - gz0) / gst, 0, grows - 1.001)
        c, r = np.floor(fx).astype(int), np.floor(fz).astype(int)
        tx, tz = fx - c, fz - r
        return (gh[r, c] * (1 - tx) + gh[r, c + 1] * tx) * (1 - tz) + (gh[r + 1, c] * (1 - tx) + gh[r + 1, c + 1] * tx) * tz

    # sea and beach (ground classes 1 and 2): no paving spreads onto them (a raised pad on the sand of 광안리 looked like a pier).
    # The 20 m cells are smoothed so the paving edge does not step.
    sr, sc = np.nonzero((gcls == 1) | (gcls == 2))
    sea = shapely.union_all(shapely.box(gx0 + sc * gst - gst / 2, gz0 + sr * gst - gst / 2, gx0 + sc * gst + gst / 2, gz0 + sr * gst + gst / 2)) if len(sr) else Polygon()
    if not sea.is_empty:
        sea = sea.simplify(6.0).buffer(-3.0, quad_segs=2).buffer(3.0, quad_segs=2)
    # open water only (class 1), for the bridge parapets: with the beach cells included, back streets on sand got walls
    wr, wc = np.nonzero(gcls == 1)
    water = shapely.union_all(shapely.box(gx0 + wc * gst - gst / 2, gz0 + wr * gst - gst / 2, gx0 + wc * gst + gst / 2, gz0 + wr * gst + gst / 2)) if len(wr) else Polygon()
    if not water.is_empty:
        water = water.simplify(6.0).buffer(-3.0, quad_segs=2).buffer(3.0, quad_segs=2)
    # runs of a lane polyline that stay near the ground (bridges and embankments split them)
    front_runs, front_d, alley_runs, alley_d = [], [], [], []
    for eid, e in edges.items():
        has_side = any(l['ped'] for l in e['lanes'])
        for l in e['lanes']:
            if len(l['shape']) < 2 or (has_side and not l['ped']):
                continue
            if not l['ped'] and e['prio'] > 4:
                continue   # trunks, ramps and links without sidewalks get no apron (only back streets and alleys do)
            xy = np.array([(p[0], p[1]) for p in l['shape']], dtype=np.float64)
            ok = np.array([p[2] for p in l['shape']]) - ground_many(xy) < 1.5
            run = []
            for i in range(len(xy)):
                if ok[i]:
                    if not run or np.hypot(*(xy[i] - run[-1])) > 0.05:
                        run.append(xy[i])
                    continue
                if len(run) >= 2:
                    (front_runs if l['ped'] else alley_runs).append(np.array(run)); (front_d if l['ped'] else alley_d).append(l['w'] / 2 + (FRONT_W if l['ped'] else APRON))
                run = []
            if len(run) >= 2:
                (front_runs if l['ped'] else alley_runs).append(np.array(run)); (front_d if l['ped'] else alley_d).append(l['w'] / 2 + (FRONT_W if l['ped'] else APRON))
    print(f'FRONTAGE runs front={len(front_runs)} alley={len(alley_runs)}', flush=True)
    paved = unary_union([R, SW])
    FRONT = Polygon()
    if front_runs:
        # flat ends: the frontage stops where the sidewalk stops (a round end bulged into alley mouths as a raised block);
        # the corners of a junction are paved from its walking areas instead (they joined the sidewalks around the corner)
        parts = list(shapely.buffer(np.array([LineString(r) for r in front_runs], dtype=object), np.array(front_d), quad_segs=2, cap_style='flat', join_style='round'))
        parts += [p.buffer(FRONT_W, quad_segs=2) for p in polys_of(walk_union, 1.0)]
        FRONT = shapely.union_all(np.array(parts, dtype=object)).difference(paved).difference(sea)
    ALLEY = Polygon()
    if alley_runs:
        # round ends: the asphalt wraps the corners where back streets meet
        ALLEY = shapely.union_all(shapely.buffer(np.array([LineString(r) for r in alley_runs], dtype=object), np.array(alley_d), quad_segs=3)).difference(paved).difference(FRONT).difference(sea)

    # differences can leave line and point leftovers in a GeometryCollection, whose .boundary is None in shapely 2: keep polygons
    FRONT = unary_union(polys_of(FRONT, 0.5)) if not FRONT.is_empty else FRONT
    ALLEY = unary_union(polys_of(ALLEY, 0.5)) if not ALLEY.is_empty else ALLEY

    # heights: the frontage continues the sidewalk level from the nearest sidewalk edge, the apron the carriageway level from the
    # nearest carriageway edge (lane heights of a lower road 8 m away made the frontage sag 1.2 m below the sidewalk beside it)
    # Both fields read the heights of the surfaces that were actually emitted, not z_many: kerbs, skirts and paving then sit on
    # the junction surfaces wherever those moved to their own level.
    road_surf = surface_field('Roads')
    front_z = surface_field('Sidewalk')
    apron_z = road_surf

    # Paving that would bridge two road levels is not built: where its height field changes by more than `limit` across a 6 m
    # cell (a sidewalk of one road beside the sidewalk of a road a storey higher) the cell is cut out, and the paving ends there
    # with its own embankment edge. Dropping only the steep triangles left torn, folded-looking slabs at such places.
    def without_level_jumps(geom, zf, limit, size=6.0):
        if geom.is_empty:
            return geom
        minx, miny, maxx, maxy = geom.bounds
        xs = np.arange(math.floor(minx / size), math.ceil(maxx / size) + 1) * size
        ys = np.arange(math.floor(miny / size), math.ceil(maxy / size) + 1) * size
        X, Y = np.meshgrid(xs, ys)
        Z = zf(np.column_stack([X.ravel(), Y.ravel()])).reshape(X.shape)
        corners = [Z[:-1, :-1], Z[1:, :-1], Z[:-1, 1:], Z[1:, 1:]]
        bad = (np.maximum.reduce(corners) - np.minimum.reduce(corners)) > limit
        if not bad.any():
            return geom
        boxes = shapely.box(X[:-1, :-1][bad], Y[:-1, :-1][bad], X[:-1, :-1][bad] + size, Y[:-1, :-1][bad] + size)
        shapely.prepare(geom)
        boxes = boxes[shapely.intersects(geom, boxes)]
        if not len(boxes):
            return geom
        cut = shapely.union_all(boxes).buffer(0.3, join_style='mitre')
        rest = geom.difference(cut)
        return unary_union(polys_of(rest, 4.0)) if not rest.is_empty else rest
    f0, a0 = FRONT.area, ALLEY.area
    FRONT = without_level_jumps(FRONT, front_z, 0.8)
    ALLEY = without_level_jumps(ALLEY, apron_z, 1.3)
    stats['frontageM2CutAtLevelJumps'] = int(f0 - FRONT.area)
    stats['apronM2CutAtLevelJumps'] = int(a0 - ALLEY.area)

    def emit_area(cat, mat, geom, lift, key, zf):
        if geom.is_empty:
            return
        minx, miny, maxx, maxy = geom.bounds
        for cx in range(int(math.floor(minx / CHUNK)), int(math.floor(maxx / CHUNK)) + 1):
            for cz in range(int(math.floor(miny / CHUNK)), int(math.floor(maxy / CHUNK)) + 1):
                part = geom.intersection(box(cx * CHUNK, cz * CHUNK, (cx + 1) * CHUNK, (cz + 1) * CHUNK))
                for p in polys_of(part, 0.05):   # thin pieces too: dropping them left slits with walls between pavings
                    ch.polygon(cat, mat, p, zf, lift, 2.5)
                    stats[key] += 1
    emit_area('Frontage', 'sidewalk', FRONT, KERB, 'frontagePieces', front_z)
    emit_area('Apron', 'road', ALLEY, -0.03, 'alleyApronPieces', apron_z)   # under the lane strips that overlap it by 0.15 m
    stats['frontageM2'] = int(FRONT.area)
    stats['alleyApronM2'] = int(ALLEY.area)

    # ---------- kerbs and skirts ----------
    lines_out = []
    course_pts = json.loads(ROUTE.read_text(encoding='utf-8'))['points']
    course_zone = prep(LineString([(p['x'], p['z']) for p in course_pts]).buffer(16.0))

    def emit(kind, geom, inside, want_inside_right, zf=None):
        zf = zf or road_surf
        inside = prep(inside)
        if geom.geom_type in ('MultiLineString', 'GeometryCollection'):
            geom = linemerge([g for g in lines_of(geom)]) if lines_of(geom) else geom
        for line in lines_of(geom):
            line = line.simplify(0.06 if kind == 'kerb' else 0.15)
            c = list(line.coords)
            if len(c) < 2 or line.length < 0.6:
                continue
            (ax, ay), (bx, by) = c[0], c[1]
            L = math.hypot(bx - ax, by - ay) or 1
            mx, my = (ax + bx) / 2, (ay + by) / 2
            rx, ry = (by - ay) / L, -(bx - ax) / L
            right_in = inside.contains(Point(mx + rx * 0.3, my + ry * 0.3))
            if right_in != want_inside_right:
                c = c[::-1]
            c = densify(c, 5.0 if kind == 'kerb' else 8.0)   # heights change slowly; 2 m made the kerb meshes 43 MB
            zs = zf(c)
            runs = [(kind, 0, len(c) - 1)]
            if kind == 'roadSkirt' and not water.is_empty:
                # A carriageway edge over water gets a concrete parapet instead of a bare slab edge. Only a true outer edge: the
                # point 1.2 m outside it must be free of road and paving (the hairline gaps between two lanes are edges of R too,
                # and a first version that also took every edge 2 m above the ground grid walled single lanes in), and not beside
                # the course, which has its own deck and rails.
                high = np.zeros(len(c), dtype=bool)
                for i in range(len(c)):
                    (ax_, ay_), (bx_, by_) = (c[i], c[i + 1]) if i + 1 < len(c) else (c[i - 1], c[i])
                    L_ = math.hypot(bx_ - ax_, by_ - ay_) or 1
                    here = Point(c[i])
                    out_pt = Point(c[i][0] + (by_ - ay_) / L_ * 1.2, c[i][1] - (bx_ - ax_) / L_ * 1.2)
                    high[i] = (water_prep.contains(here) and water_prep.contains(out_pt) and not low_prep.contains(out_pt)
                               and not swf_prep.contains(out_pt) and not course_zone.contains(here))
                seg = high[:-1] & high[1:]
                runs, s0 = [], 0
                for k in range(1, len(seg) + 1):
                    if k == len(seg) or seg[k] != seg[s0]:
                        runs.append(('roadParapet' if seg[s0] else kind, s0, k))
                        s0 = k
            for run_kind, i0, i1 in runs:
                flat = []
                for (x, y), zz in zip(c[i0:i1 + 1], zs[i0:i1 + 1]):
                    flat += [round(x, 3), round(float(zz), 3), round(y, 3)]
                lines_out.append({'kind': run_kind, 'p': flat})
                stats[run_kind] += 1

    SWF = unary_union([SW, FRONT])                 # everything raised to sidewalk height
    LOW = unary_union([R, ALLEY])                  # everything at road height
    assert not SWF.is_empty and not R.is_empty, 'no sidewalks or no roads: the network is degenerate'
    near_low = LOW.buffer(0.3)
    near_swf = SWF.buffer(0.3)
    low_prep, swf_prep, water_prep = prep(near_low), prep(near_swf), prep(water)
    emit('kerb', SWF.boundary.intersection(near_low), SWF, True)          # sidewalk on the right of the line
    # the outer edge of the paving: sidewalk-and-frontage level (the frontage height field also matches the sidewalk edges)
    emit('sidewalkSkirt', SWF.boundary.difference(near_low), SWF, False, front_z)  # outside (ground) on the right
    emit('roadSkirt', R.boundary.difference(near_swf).difference(ALLEY.buffer(0.3)), R, False)
    if not ALLEY.is_empty:
        emit('apronSkirt', ALLEY.boundary.difference(near_swf).difference(R.buffer(0.3)), ALLEY, False, apron_z)

    # ---------- paint ----------
    def line_quads(mat, shape, off, dash=None, lift=EPS_LIFT, trim0=0.0, trim1=0.0, half=LINE):
        """One quad per polyline segment (split only at dash ends), solid or dashed (on, off) metres."""
        c = [(p[0], p[1], p[2]) for p in offset_polyline(shape, off)]
        cum = [0.0]
        for a, b in zip(c, c[1:]):
            cum.append(cum[-1] + math.dist(a[:2], b[:2]))
        total = cum[-1]
        lo_s, hi_s = trim0, total - trim1
        if hi_s - lo_s < 0.5:
            return
        if dash:
            period = dash[0] + dash[1]
            on = []
            k = math.floor(lo_s / period)
            while k * period < hi_s:
                a0, a1 = max(k * period, lo_s), min(k * period + dash[0], hi_s)
                if a1 - a0 > 0.2:
                    on.append((a0, a1))
                k += 1
        else:
            on = [(lo_s, hi_s)]

        def at(s):
            i = max(0, min(len(c) - 2, int(np.searchsorted(cum, s, side='right')) - 1))
            seg = cum[i + 1] - cum[i]
            t = (s - cum[i]) / seg if seg > 1e-6 else 0.0
            return tuple(c[i][k] + (c[i + 1][k] - c[i][k]) * t for k in range(3)), i

        verts, tris = [], []
        for s0, s1 in on:
            cuts = [s0] + [s for s in cum if s0 < s < s1] + [s1]
            for u0, u1 in zip(cuts, cuts[1:]):
                (a, _), (b, _) = at(u0), at(u1)
                dx, dz = b[0] - a[0], b[1] - a[1]
                L = math.hypot(dx, dz)
                if L < 0.05:
                    continue
                nx, nz = dz / L * half, -dx / L * half
                za, zb = a[2] + lift, b[2] + lift
                base = len(verts)
                verts += [(a[0] - nx, za, a[1] - nz), (a[0] + nx, za, a[1] + nz), (b[0] + nx, zb, b[1] + nz), (b[0] - nx, zb, b[1] - nz)]
                tris += [base, base + 3, base + 2, base, base + 2, base + 1]
        if tris:
            ch.add('Paint', mat, verts, tris)

    tl_junction_ids = {jid for jid, j in junctions.items() if 'traffic_light' in j['type']}
    for eid, e in edges.items():
        veh = [l for l in e['lanes'] if not l['ped']]
        if not veh:
            continue
        has_side = any(l['ped'] for l in e['lanes'])
        twin = eid[:-1] if eid.endswith('r') else eid + 'r'
        two_way = twin in edges
        length = LineString([(p[0], p[1]) for p in veh[0]['shape']]).length
        if length < 4:
            continue
        # lane dividers (same direction): dashed white, kept clear of the last 12 m before a junction (solid zone not painted)
        for a, b in zip(veh, veh[1:]):
            line_quads('white', a['shape'], -a['w'] / 2, dash=(3.0, 5.0), trim0=3.0, trim1=6.0)
        last = veh[-1]
        # centre line by road size (as on Korean streets): none on back streets and alleys (no sidewalk, priority 2-4), one yellow
        # line on small streets with sidewalks (4), the double yellow on tertiary and larger roads
        if two_way and not eid.endswith('r') and (e['prio'] >= 5 or (e['prio'] == 4 and has_side)):
            for off in ((-0.15, 0.15) if e['prio'] >= 5 else (0.0,)):
                line_quads('yellow', last['shape'], -last['w'] / 2 + off, trim0=1.0, trim1=1.0)
        # centre divider fence on wide arteries (two lanes and more each way), along the real centre line and clear of the
        # junctions. It used to follow the course's centre line, which on some stretches lies a lane away from the SUMO centre:
        # the fence stood in the oncoming lane.
        if two_way and not eid.endswith('r') and e['prio'] >= 8 and len(veh) >= 2 and length > 40:
            centre = LineString(offset_polyline(last['shape'], -last['w'] / 2))
            part = substring(centre, 10.0, centre.length - 10.0)
            if part.geom_type == 'LineString' and part.length > 12:
                flat = []
                for x, y, zz in densify(list(part.coords), 6.0):
                    flat += [round(x, 3), round(zz, 3), round(y, 3)]
                lines_out.append({'kind': 'medianFence', 'p': flat})
                stats['medianFences'] += 1
        if not has_side and len(veh) >= 1 and veh[0]['w'] >= 3.0 and length > 15 and e['prio'] >= 5:
            line_quads('white', veh[0]['shape'], veh[0]['w'] / 2 - 0.3, trim0=2.0, trim1=2.0)
        # back streets: a solid yellow line 0.2 m inside each asphalt edge (no-parking line seen along every 광안동 alley)
        if not has_side and e['prio'] <= 4 and veh[0]['w'] >= 2.6 and length > 12:
            line_quads('yellow', veh[0]['shape'], veh[0]['w'] / 2 - 0.2, trim0=1.5, trim1=1.5, half=0.06)
            if not two_way:
                line_quads('yellow', last['shape'], -last['w'] / 2 + 0.2, trim0=1.5, trim1=1.5, half=0.06)
            stats['alleyEdgeLines'] += 1
        # stop line at every signal and before a crossing
        end_j = e['to']
        if end_j in tl_junction_ids or end_j in crossing_junctions_of(crossings):
            right = offset_polyline(veh[0]['shape'], veh[0]['w'] / 2)[-1]
            left = offset_polyline(last['shape'], -last['w'] / 2)[-1]
            sh = veh[0]['shape']
            dx, dz = sh[-1][0] - sh[-2][0], sh[-1][1] - sh[-2][1]
            L = math.hypot(dx, dz) or 1
            ux, uz = dx / L, dz / L
            back = 1.2
            p0 = (right[0] - ux * back, right[1] - uz * back)
            p1 = (left[0] - ux * back, left[1] - uz * back)
            z = sh[-1][2] + EPS_LIFT   # the stop line lies on the lane strip: the lane's own end height
            w = 0.45
            ch.add('Paint', 'white', [(p0[0], z, p0[1]), (p1[0], z, p1[1]), (p1[0] - ux * w, z, p1[1] - uz * w), (p0[0] - ux * w, z, p0[1] - uz * w)],
                   [0, 1, 2, 0, 2, 3] if (p1[0] - p0[0]) * (-uz) - (p1[1] - p0[1]) * (-ux) < 0 else [0, 2, 1, 0, 3, 2])
            stats['stopLines'] += 1

    # zebra crossings: 0.5 m bars every 1.0 m along the crossing, as long as the crossing is wide. netconvert guesses crossings
    # per arm, and at many-armed junctions they lie over each other in an X: a crossing that overlaps one already painted (the
    # longer ones go first) is not painted.
    painted_crossings = []
    for c in sorted(crossings, key=lambda c: -math.dist(c['shape'][0][:2], c['shape'][-1][:2]) if len(c['shape']) >= 2 else 0.0):
        sh = c['shape']
        if len(sh) < 2:
            continue
        a, b = sh[0], sh[-1]
        dx, dz = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dz)
        if L < 2:
            continue
        footprint = LineString([(a[0], a[1]), (b[0], b[1])]).buffer(c['w'] / 2, cap_style='flat')
        if any(footprint.intersection(q).area > 1.0 for q in painted_crossings):
            stats['crossingsNotPaintedOverlap'] += 1
            continue
        painted_crossings.append(footprint)
        ux, uz = dx / L, dz / L
        nx, nz = uz, -ux
        hw = c['w'] / 2 - 0.25
        t = 0.6
        cross_z = zj(c['id'][1:].rsplit('_c', 1)[0])   # the crossing's own junction, each bar corner on its surface
        while t + 0.5 <= L - 0.4:
            q0 = (a[0] + ux * t, a[1] + uz * t)
            q1 = (a[0] + ux * (t + 0.5), a[1] + uz * (t + 0.5))
            corners = [(q0[0] - nx * hw, q0[1] - nz * hw), (q1[0] - nx * hw, q1[1] - nz * hw), (q1[0] + nx * hw, q1[1] + nz * hw), (q0[0] + nx * hw, q0[1] + nz * hw)]
            v = [(p[0], float(zz) + EPS_LIFT + 0.003, p[1]) for p, zz in zip(corners, cross_z(corners))]
            # orientation: compute signed area in plan and emit clockwise
            area = sum((v[i][0] * v[(i + 1) % 4][2] - v[(i + 1) % 4][0] * v[i][2]) for i in range(4))
            ch.add('Paint', 'white', v, [0, 1, 2, 0, 2, 3] if area < 0 else [0, 2, 1, 0, 3, 2])
            t += 1.0
        stats['crossings'] += 1

    # left-turn guide lines (유도선): white dashes along the left edge of the left turn through a large junction of arteries, one
    # per pair of roads (the innermost turning lane). The big junctions were bare asphalt from above.
    nextint, guide = {}, {}
    for c in tree.findall('connection'):
        if c.get('from', '').startswith(':'):
            nextint[c.get('from') + '_' + c.get('fromLane')] = c.get('via')
        elif c.get('dir') in ('l', 'L') and c.get('via') and c.get('from') in edges:
            key, lane = (c.get('from'), c.get('to')), int(c.get('fromLane'))
            if key not in guide or lane > guide[key][0]:
                guide[key] = (lane, c.get('via'))
    for (frm, _to), (_lane, via) in guide.items():
        jid = edges[frm]['to']
        if edges[frm]['prio'] < 8 or j_class.get(jid, 0) < 8:
            continue
        shape, v, guard = [], via, 0
        while v and v in internal_shapes and guard < 4:
            shape += internal_shapes[v] if not shape else internal_shapes[v][1:]
            v = nextint.get(v)
            guard += 1
        if len(shape) < 2 or LineString([(p[0], p[1]) for p in shape]).length < 18.0:
            continue
        dense = densify(shape, 2.0)
        zs = zj(jid)(np.array([(p[0], p[1]) for p in dense]))
        line_quads('white', [(p[0], p[1], float(zz)) for p, zz in zip(dense, zs)], -1.5, dash=(1.0, 1.5), lift=0.04, trim0=2.0, trim1=2.0, half=0.06)
        stats['leftTurnGuides'] += 1

    # ---------- signals: one head per controlled incoming edge, on the far side, arm over the lanes ----------
    heads = []
    for eid, ls in links.items():
        e = edges[eid]
        veh = [l for l in e['lanes'] if not l['ped']]
        if not veh:
            continue
        tl = ls[0][0]
        if tl not in prog_index:
            continue
        j = junctions.get(e['to'])
        if j is None or len(j['shape']) < 3:
            continue
        sh = veh[0]['shape']
        dx, dz = sh[-1][0] - sh[-2][0], sh[-1][1] - sh[-2][1]
        L = math.hypot(dx, dz) or 1
        ux, uz = dx / L, dz / L
        rx, rz = uz, -ux
        right = offset_polyline(veh[0]['shape'], veh[0]['w'] / 2)[-1]
        left = offset_polyline(veh[-1]['shape'], -veh[-1]['w'] / 2)[-1]
        mid = ((right[0] + left[0]) / 2, (right[1] + left[1]) / 2)
        width = math.dist(right[:2], left[:2])
        jpoly = make_valid(Polygon([(p[0], p[1]) for p in j['shape']]))
        ray = LineString([mid, (mid[0] + ux * 80, mid[1] + uz * 80)])
        hit = ray.intersection(jpoly.boundary)
        far = 0.0
        for g in getattr(hit, 'geoms', [hit]):
            if g.is_empty:
                continue
            for q in (g.coords if g.geom_type != 'Point' else [g.coords[0]]):
                d = (q[0] - mid[0]) * ux + (q[1] - mid[1]) * uz
                if 0 < d < 60:
                    far = max(far, d)
        if far <= 0:
            far = 12.0
        lateral = width / 2 + 1.6
        bx, bz = mid[0] + ux * (far + 1.5) + rx * lateral, mid[1] + uz * (far + 1.5) + rz * lateral
        groups = {'s': [], 'l': [], 'r': []}
        for _, idx, d in ls:
            g = 's' if d == 's' else ('l' if d in ('l', 'L', 't') else 'r')
            groups[g].append(idx)
        head_z = zj(e['to'])
        heads.append({'x': round(bx, 2), 'y': round(float(head_z((bx, bz))[0]), 2), 'z': round(bz, 2), 'dx': round(-rx, 4), 'dz': round(-rz, 4),
                      'fx': round(-ux, 4), 'fz': round(-uz, 4), 'arm': round(min(lateral - 0.5, 8.0), 2), 'prog': prog_index[tl],
                      'px': round(mid[0], 2), 'py': round(float(head_z(mid)[0]), 2), 'pz': round(mid[1], 2), 'ux': round(ux, 4), 'uz': round(uz, 4),
                      'half': round(width / 2, 2), 's': sorted(groups['s']), 'l': sorted(groups['l']), 'r': sorted(groups['r'])})
    stats['signalHeads'] = len(heads)

    # lane centre lines for the collider sweep in Unity, and the network connectivity (directed, through SUMO connections)
    lane_lines = []
    for e in edges.values():
        for l in e['lanes']:
            if l['ped'] or len(l['shape']) < 2:
                continue
            lane_lines.append({'p': [round(v, 2) for q in l['shape'] for v in (q[0], q[2], q[1])]})
    succ = collections.defaultdict(set)
    for c in tree.findall('connection'):
        if c.get('from') in edges and c.get('to') in edges:
            succ[c.get('from')].add(c.get('to'))
    pred = collections.defaultdict(set)
    for a, bs in succ.items():
        for b in bs:
            pred[b].add(a)
    veh_edges = [eid for eid, e in edges.items() if any(not l['ped'] for l in e['lanes'])]

    stats['vehicleEdges'] = len(veh_edges)
    stats['deadEndEdges'] = sum(1 for eid in veh_edges if not succ[eid])

    jpolys = []
    for j in junctions.values():
        if len(j['shape']) >= 3:
            jpolys.append({'p': [round(v, 2) for q in j['shape'] for v in (q[0], q[1])]})

    # crossing ends for street furniture in Unity (tactile blocks, bollards): the end point, the direction into the road, width,
    # and whether sidewalk paving lies behind that end
    SWF_prep = prep(SWF)
    cross_out = []
    for c in crossings:
        sh = c['shape']
        if len(sh) < 2:
            continue
        a, b = sh[0], sh[-1]
        L = math.dist(a[:2], b[:2])
        if L < 2:
            continue
        ux, uz = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        for p, sx, sz in ((a, ux, uz), (b, -ux, -uz)):
            behind = (p[0] - sx * 0.8, p[1] - sz * 0.8)
            if not SWF_prep.contains(Point(behind)):
                continue
            end_z = float(zj(c['id'][1:].rsplit('_c', 1)[0])(behind)[0])
            cross_out.append({'x': round(p[0], 2), 'y': round(end_z + KERB, 3), 'z': round(p[1], 2), 'ux': round(sx, 4), 'uz': round(sz, 4),
                              'w': round(c['w'], 2)})
    stats['crossingEnds'] = len(cross_out)

    # closures: a barrier with cones across every road that runs into a closed junction, 9 m before it (or half way on a short
    # road), and 4 m before every dead end (roads cut at the map edge, roads that end at the sea or at a wall), unless the old
    # network data already closes that spot
    closures = []
    dead_ends = {j.get('id') for j in tree.findall('junction') if j.get('type') == 'dead_end'}
    old_net = GROUND.parent / 'BusanSliceNetwork.json'
    taken = [(c['x'], c['z']) for c in (json.loads(old_net.read_text(encoding='utf-8')).get('closures') or [])] if old_net.exists() else []
    for eid, e in edges.items():
        veh = [l for l in e['lanes'] if not l['ped'] and len(l['shape']) >= 2]
        if not veh:
            continue
        centre = LineString(veh[0]['shape'])
        sh = veh[0]['shape']
        if not edge_open(eid) and e['from'] not in closed_all and centre.length >= SHORT_LANE:
            # a closed road leaving an open junction: the barrier stands 5 m into it, facing the junction
            at = centre.interpolate(min(5.0, centre.length * 0.4))
            dx, dz = sh[1][0] - sh[0][0], sh[1][1] - sh[0][1]
        elif edge_open(eid) and e['to'] in dead_ends:
            at = centre.interpolate(centre.length - min(4.0, centre.length * 0.5))
            dx, dz = sh[-1][0] - sh[-2][0], sh[-1][1] - sh[-2][1]
        else:
            continue
        L = math.hypot(dx, dz) or 1
        ux, uz = dx / L, dz / L
        lx, lz = -uz, ux   # left of travel
        one_way_width = sum(l['w'] for l in veh)
        twin = eid[:-1] if eid.endswith('r') else eid + 'r'
        if twin in edges:
            off, width = one_way_width - veh[0]['w'] / 2, 2 * one_way_width
        else:
            off, width = (one_way_width - veh[0]['w']) / 2, one_way_width
        cx, cz = at.x + lx * off, at.y + lz * off
        if any(math.hypot(cx - tx, cz - tz) < 6.0 for tx, tz in taken):
            continue
        taken.append((cx, cz))
        closures.append({'x': round(cx, 2), 'y': round(at.z, 2), 'z': round(cz, 2), 'dx': round(ux, 4), 'dz': round(uz, 4), 'w': round(width, 2)})
    drivable = sorted(eid for eid in edges if edge_open(eid))
    stats['deadEndJunctions'] = len(dead_ends)
    stats['closedJunctions'] = len(closed_all)
    stats['closedEdges'] = len(edges) - len(drivable)
    stats['junctionGroupsMerged'] = merged_groups
    stats['closures'] = len(closures)

    # ---------- ground under the lanes ----------
    # The 20 m ground grid was lowered under the roads of the old network only. 16 SUMO lanes run under it (e1655 by 5.8 m at an
    # underpass, the hillside alley e2349 for 40 m): the driver saw the ground from below. Every grid cell that rises above a
    # vehicle lane or a junction's turn lanes is pressed down to 0.3 m under it, and the grid file is written back.
    pressed = 0

    def press(P):
        nonlocal pressed
        over = ground_many(P[:, :2]) > P[:, 2] - 0.15
        for x, y, z in P[over]:
            c = int(min(max((x - gx0) / gst, 0), gcols - 1.001))
            r = int(min(max((y - gz0) / gst, 0), grows - 1.001))
            for rr, cc in ((r, c), (r, c + 1), (r + 1, c), (r + 1, c + 1)):
                if gh[rr, cc] > z - 0.3:
                    gh[rr, cc] = z - 0.3
                    pressed += 1
    for e in edges.values():
        for l in e['lanes']:
            if l['ped'] or len(l['shape']) < 2:
                continue
            for off in (0.0, l['w'] / 2, -l['w'] / 2):
                line = l['shape'] if off == 0.0 else offset_polyline(l['shape'], off)
                press(np.array(densify(line, 2.0), dtype=np.float64))
    for own in jsamp.values():
        if own:
            press(np.array(own, dtype=np.float64))
    if pressed:
        G['h'] = [round(float(v), 3) for v in gh.ravel()]
        GROUND.write_text(json.dumps(G, separators=(',', ':')), encoding='utf-8')
    stats['groundCellsPressedUnderLanes'] = pressed

    out = {'note': 'Generated by tools/export-busan-sumo-geometry.py from SUMO netconvert output (EPL-2.0 tool; data from OpenStreetMap, ODbL).',
           'meshes': ch.json(), 'lines': lines_out, 'heads': heads, 'programs': programs, 'junctions': jpolys, 'lanes': lane_lines,
           'crossings': cross_out, 'closures': closures, 'drivable': drivable}
    OUT.write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
    tri = sum(len(m['t']) // 3 for m in out['meshes'])
    by = collections.Counter()
    for m in out['meshes']:
        by[m['cat'] + '/' + m['mat']] += len(m['t']) // 3
    print('STEEP PAVING LEFT OUT', dict(ch.dropped))
    print('EXPORT', dict(stats), 'triangles', tri, dict(by), 'programs', len(programs), 'MB %.1f' % (OUT.stat().st_size / 1048576))


_cj = None


def crossing_junctions_of(crossings):
    global _cj
    if _cj is None:
        _cj = {c['id'][1:].rsplit('_c', 1)[0] for c in crossings}
    return _cj


if __name__ == '__main__':
    main()
