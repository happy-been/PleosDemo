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
from shapely.ops import linemerge, unary_union
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / 'build/busan-sumo/busan.net.xml'
OUT = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanSumoGeometry.json'
GROUND = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanSliceGround.json'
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

    def add(self, cat, mat, verts, tris):
        # drop zero-area triangles (repeated outline points)
        keep = []
        for k in range(0, len(tris), 3):
            a, b, c = verts[tris[k]], verts[tris[k + 1]], verts[tris[k + 2]]
            if abs((b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0])) > 1e-4:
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

    def polygon(self, cat, mat, poly, z_of, lift=0.0, step=3.0):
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
        self.add(cat, mat, verts, tris)

    def json(self):
        out = []
        for (cat, mat, cx, cz), (v, t) in sorted(self.m.items()):
            out.append({'cat': cat, 'mat': mat, 'cx': cx, 'cz': cz, 'v': v, 't': t})
        return out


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
    for e in tree.findall('edge'):
        f = e.get('function')
        ls = []
        for l in e.findall('lane'):
            sh = pts(l.get('shape'))
            sh = [(p[0], p[1], p[2] if len(p) > 2 else 0.0) for p in sh]
            ls.append({'id': l.get('id'), 'index': int(l.get('index')), 'w': float(l.get('width', 3.2)), 'shape': sh,
                       'ped': l.get('allow') == 'pedestrian'})
        if f == 'internal':
            for l in ls:
                if not l['ped'] and len(l['shape']) >= 2:
                    # the car's track only (lane width - 0.8 m): the full lane width ate the sidewalk corners of every turn
                    line = LineString([(p[0], p[1]) for p in l['shape']])
                    drive_lines.append(line)
                    drive_paths.append(line.buffer(max(1.0, l['w'] / 2 - 0.4), cap_style='flat', quad_segs=2))
        if f == 'crossing':
            crossings.extend(ls)
        elif f == 'walkingarea':
            walks.extend(ls)
        elif f is None:
            edges[e.get('id')] = {'from': e.get('from'), 'to': e.get('to'), 'lanes': sorted(ls, key=lambda q: q['index']),
                                  'prio': int(e.get('priority', 4))}
    junctions = {}
    for j in tree.findall('junction'):
        if j.get('type') == 'internal' or not j.get('shape'):
            continue
        junctions[j.get('id')] = {'type': j.get('type'), 'x': float(j.get('x')), 'y': float(j.get('y')), 'z': float(j.get('z', 0)),
                                  'shape': pts(j.get('shape'))}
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

    ch = Chunks()
    road_polys, side_polys = [], []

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
                side_polys.append(plan.buffer(half, cap_style='flat', join_style='mitre'))
                stats['sidewalkLanes'] += 1
            else:
                # the two directions of a road are separate SUMO lane polylines whose shared edge wanders by up to ~0.2 m on curves:
                # an overlap keeps the collider free of hairline cracks (the car's ground rays fell through them)
                # both ends pushed 0.4 m into the junction area as well, so lane and junction pieces overlap instead of touching
                (x0, y0, z0), (x1, y1, _z1) = sh[0], sh[1]
                L0 = math.hypot(x1 - x0, y1 - y0) or 1
                (xa, ya, _za), (xb, yb, zb) = sh[-2], sh[-1]
                L1 = math.hypot(xb - xa, yb - ya) or 1
                sh = [(x0 - (x1 - x0) / L0 * 0.4, y0 - (y1 - y0) / L0 * 0.4, z0)] + list(sh) + [(xb + (xb - xa) / L1 * 0.4, yb + (yb - ya) / L1 * 0.4, zb)]
                left = offset_polyline(sh, -(half + 0.15))
                right = offset_polyline(sh, half + 0.15)
                ch.strip('Roads', 'road', [(p[0], p[2], p[1]) for p in left], [(p[0], p[2], p[1]) for p in right])
                road_polys.append(plan.buffer(half, cap_style='flat', join_style='mitre'))
                stats['roadLanes'] += 1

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
            if crossing_len <= 2.0 and overlap <= 1.0:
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
            ch.polygon('Roads', 'road', p, z_many, 0.0, 2.0)
            road_polys.append(p)
            stats['alleyMouthsOpenedPieces'] += 1
    for p in polys_of(walk_union, 0.2):
        ch.polygon('Sidewalk', 'sidewalk', p, z_many, KERB, 2.0)
        side_polys.append(p)
        stats['walkingAreas'] += 1
    # spatial index of the walking-area pieces: each junction is cut only by the pieces near it (buffering the whole union once per
    # junction took over 10 minutes)
    walk_pieces = polys_of(walk_union, 0.0) if not walk_union.is_empty else []
    walk_tree = shapely.STRtree(walk_pieces) if walk_pieces else None
    invalid = 0
    for jid, j in junctions.items():
        if len(j['shape']) < 3:
            continue
        poly = Polygon([(p[0], p[1]) for p in j['shape']])
        if not poly.is_valid:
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
        for p in polys_of(surface, 0.3):
            ch.polygon('Roads', 'road', p, z_many, 0.0, 2.5)
            road_polys.append(p)
            stats['junctionPieces'] += 1
    stats['junctionsRepaired'] = invalid

    R = unary_union([p.buffer(0) for p in road_polys])
    # vehicle paths that leave the junction outline (or were left uncovered) are paved as well, and so are the walking-area
    # scraps the car tracks cut off
    if not DRIVE.is_empty:
        extra = unary_union([DRIVE] + cut_scraps).difference(R.buffer(-0.05) if not R.is_empty else R)
        for p in polys_of(extra, 0.05):
            ch.polygon('Roads', 'road', p, z_many, 0.0, 2.0)
            road_polys.append(p)
            stats['vehiclePathPatches'] += 1
        R = unary_union([p.buffer(0) for p in road_polys])
    SW = unary_union([p.buffer(0) for p in side_polys])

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
    def edge_height_field(geom, lift):
        pts_ = []
        for ln in lines_of(geom.boundary):
            pts_.extend(densify(list(ln.coords), 1.0))
        if not pts_:
            return lambda xy: z_many(xy) + lift
        xy_ = np.array(pts_, dtype=np.float64)
        z_ = z_many(xy_) + lift
        tree_ = cKDTree(xy_)

        def f(xy):
            xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
            d, i = tree_.query(xy, k=min(3, len(xy_)))
            d, i = np.atleast_2d(d), np.atleast_2d(i)
            w = 1.0 / (d * d + 0.05)
            return (w * z_[i]).sum(axis=1) / w.sum(axis=1)
        return f
    front_z = edge_height_field(SW, 0.0) if not SW.is_empty else z_many
    apron_z = edge_height_field(R, 0.0) if not R.is_empty else z_many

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

    def emit(kind, geom, inside, want_inside_right, zf=None):
        zf = zf or z_many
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
            flat = []
            for (x, y), zz in zip(c, zs):
                flat += [round(x, 3), round(float(zz), 3), round(y, 3)]
            lines_out.append({'kind': kind, 'p': flat})
            stats[kind] += 1

    SWF = unary_union([SW, FRONT])                 # everything raised to sidewalk height
    LOW = unary_union([R, ALLEY])                  # everything at road height
    assert not SWF.is_empty and not R.is_empty, 'no sidewalks or no roads: the network is degenerate'
    near_low = LOW.buffer(0.3)
    near_swf = SWF.buffer(0.3)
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
            z = z_of((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2) + EPS_LIFT
            w = 0.45
            ch.add('Paint', 'white', [(p0[0], z, p0[1]), (p1[0], z, p1[1]), (p1[0] - ux * w, z, p1[1] - uz * w), (p0[0] - ux * w, z, p0[1] - uz * w)],
                   [0, 1, 2, 0, 2, 3] if (p1[0] - p0[0]) * (-uz) - (p1[1] - p0[1]) * (-ux) < 0 else [0, 2, 1, 0, 3, 2])
            stats['stopLines'] += 1

    # zebra crossings: 0.5 m bars every 1.0 m along the crossing, as long as the crossing is wide
    for c in crossings:
        sh = c['shape']
        if len(sh) < 2:
            continue
        a, b = sh[0], sh[-1]
        dx, dz = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dz)
        if L < 2:
            continue
        ux, uz = dx / L, dz / L
        nx, nz = uz, -ux
        hw = c['w'] / 2 - 0.25
        t = 0.6
        while t + 0.5 <= L - 0.4:
            q0 = (a[0] + ux * t, a[1] + uz * t)
            q1 = (a[0] + ux * (t + 0.5), a[1] + uz * (t + 0.5))
            z = z_of((q0[0] + q1[0]) / 2, (q0[1] + q1[1]) / 2) + EPS_LIFT + 0.003
            v = [(q0[0] - nx * hw, z, q0[1] - nz * hw), (q1[0] - nx * hw, z, q1[1] - nz * hw), (q1[0] + nx * hw, z, q1[1] + nz * hw), (q0[0] + nx * hw, z, q0[1] + nz * hw)]
            # orientation: compute signed area in plan and emit clockwise
            area = sum((v[i][0] * v[(i + 1) % 4][2] - v[(i + 1) % 4][0] * v[i][2]) for i in range(4))
            ch.add('Paint', 'white', v, [0, 1, 2, 0, 2, 3] if area < 0 else [0, 2, 1, 0, 3, 2])
            t += 1.0
        stats['crossings'] += 1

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
        heads.append({'x': round(bx, 2), 'y': round(z_of(bx, bz), 2), 'z': round(bz, 2), 'dx': round(-rx, 4), 'dz': round(-rz, 4),
                      'fx': round(-ux, 4), 'fz': round(-uz, 4), 'arm': round(min(lateral - 0.5, 8.0), 2), 'prog': prog_index[tl],
                      'px': round(mid[0], 2), 'py': round(z_of(*mid), 2), 'pz': round(mid[1], 2), 'ux': round(ux, 4), 'uz': round(uz, 4),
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
            cross_out.append({'x': round(p[0], 2), 'y': round(z_of(*behind) + KERB, 3), 'z': round(p[1], 2), 'ux': round(sx, 4), 'uz': round(sz, 4),
                              'w': round(c['w'], 2)})
    stats['crossingEnds'] = len(cross_out)

    out = {'note': 'Generated by tools/export-busan-sumo-geometry.py from SUMO netconvert output (EPL-2.0 tool; data from OpenStreetMap, ODbL).',
           'meshes': ch.json(), 'lines': lines_out, 'heads': heads, 'programs': programs, 'junctions': jpolys, 'lanes': lane_lines,
           'crossings': cross_out}
    OUT.write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
    tri = sum(len(m['t']) // 3 for m in out['meshes'])
    by = collections.Counter()
    for m in out['meshes']:
        by[m['cat'] + '/' + m['mat']] += len(m['t']) // 3
    print('EXPORT', dict(stats), 'triangles', tri, dict(by), 'programs', len(programs), 'MB %.1f' % (OUT.stat().st_size / 1048576))


_cj = None


def crossing_junctions_of(crossings):
    global _cj
    if _cj is None:
        _cj = {c['id'][1:].rsplit('_c', 1)[0] for c in crossings}
    return _cj


if __name__ == '__main__':
    main()
