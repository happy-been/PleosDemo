"""Independent check of the generated Busan road network (does not import the generator).

Reads BusanSliceRoute.json, BusanSliceNetwork.json and the OSM street cache, and answers:
  - does every road end at a junction, at the course, at a marked closure, or at a dead end that
    really exists in OSM? Anything else is a road that stops in the middle of nowhere.
  - can every road be reached from the course?
A dead end within 30 m of the OSM fetch box does not count as real, because the road may simply continue
outside the cached data.
Exit code 1 when an artificial dead end or an unreachable road exists.
Run: py -3 tools/check-busan-network.py
"""
import collections
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data'
ORIGIN_LON, ORIGIN_LAT, RADIUS = 129.06, 35.12, 6371000.0
CLASS_NAMES = {0: 'primary', 1: 'secondary', 2: 'tertiary', 3: 'residential', 4: 'living', 5: 'link', 6: 'alley'}


def project(g):
    return (RADIUS * math.radians(g['lon'] - ORIGIN_LON) * math.cos(math.radians(ORIGIN_LAT)),
            RADIUS * math.radians(g['lat'] - ORIGIN_LAT))


def polyline_km(p):
    return float(np.hypot(*np.diff(p[:, [0, 2]], axis=0).T).sum()) / 1000.0


def main():
    route = json.loads((DATA / 'BusanSliceRoute.json').read_text(encoding='utf-8'))
    net = json.loads((DATA / 'BusanSliceNetwork.json').read_text(encoding='utf-8'))
    osm = json.loads((ROOT / 'docs/concepts/busan-slice-streets-osm.json').read_text(encoding='utf-8'))

    pos, neighbours = {}, collections.defaultdict(set)
    for way in osm['elements']:
        for node, g in zip(way['nodes'], way['geometry']):
            pos[node] = project(g)
        for a, b in zip(way['nodes'], way['nodes'][1:]):
            neighbours[a].add(b)
            neighbours[b].add(a)
    node_ids = list(pos)
    node_tree = cKDTree(np.array([pos[n] for n in node_ids]))

    points = route['points']
    course = np.array([[p['x'], p['z']] for p in points])
    half = np.array([p['w'] / 2 for p in points])
    elevated = np.array([p['el'] for p in points])
    course_s = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(course, axis=0).T))])
    # 1 m spacing: the course points are 15 m apart, so distance to the nearest point overstates the gap
    fine_s = np.arange(0.0, course_s[-1], 1.0)
    fine = np.column_stack([np.interp(fine_s, course_s, course[:, 0]), np.interp(fine_s, course_s, course[:, 1])])
    fine_index = np.clip(np.searchsorted(course_s, fine_s), 0, len(points) - 1)
    course_tree = cKDTree(fine)
    south, west, north, east = osm['bbox']
    box_min = project({'lon': west, 'lat': south})
    box_max = project({'lon': east, 'lat': north})

    roads = [np.array(r['p']).reshape(-1, 3) for r in net['roads']]
    meta = net['roads']
    closures = np.array([[c['x'], c['z']] for c in net.get('closures', [])]).reshape(-1, 2)
    closure_tree = cKDTree(closures) if len(closures) else None

    ends = [(i, 0, r[0]) for i, r in enumerate(roads)] + [(i, 1, r[-1]) for i, r in enumerate(roads)]
    end_tree = cKDTree(np.array([[e[2][0], e[2][2]] for e in ends]))
    vertices, owners = [], []
    for i, r in enumerate(roads):
        for q in r:
            vertices.append((q[0], q[2]))
            owners.append(i)
    vertex_tree = cKDTree(np.array(vertices))

    parent = list(range(len(roads)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    attached = set()
    mouth_s = []
    artificial, real, closed = [], [], []
    for road, _, q in ends:
        x, z = q[0], q[2]
        dist, fi = course_tree.query((x, z))
        ci = fine_index[fi]
        for other in end_tree.query_ball_point((x, z), 1.5):
            if ends[other][0] != road:
                parent[find(road)] = find(ends[other][0])
        joined = {owners[v] for v in vertex_tree.query_ball_point((x, z), meta[road]['w'] / 2 + 1.0) if owners[v] != road}
        for other in joined:
            parent[find(road)] = find(other)
        shared = [o for o in end_tree.query_ball_point((x, z), 1.5) if ends[o][0] != road]
        if dist < half[ci] + 1.5 and not elevated[ci]:
            attached.add(road)
            mouth_s.append(fine_s[fi])
            continue
        if shared or joined:
            continue
        if closure_tree is not None and closure_tree.query((x, z))[0] < 3.0:
            closed.append((x, z))
            continue
        d_node, ni = node_tree.query((x, z))
        degree = len(neighbours[node_ids[ni]])
        row = (round(x), round(z), CLASS_NAMES.get(meta[road]['cls'], '?'), meta[road]['way'], round(float(dist)))
        near_box_edge = min(x - box_min[0], box_max[0] - x, z - box_min[1], box_max[1] - z) < 30.0
        (real if d_node < 2.5 and degree <= 1 and not near_box_edge else artificial).append(row)

    comps = collections.Counter(find(i) for i in range(len(roads)))
    course_roots = {find(i) for i in attached}
    unreachable = [i for i in range(len(roads)) if find(i) not in course_roots]

    km = collections.Counter()
    for r, m in zip(roads, meta):
        km[CLASS_NAMES.get(m['cls'], '?')] += polyline_km(r)
    print(f'roads={len(roads)} junctions={len(net["junctions"])} totalKm={sum(km.values()):.1f} byClassKm={ {k: round(v, 1) for k, v in km.most_common()} }')
    print(f'components={len(comps)} attachedToCourse={len(attached)} unreachableRoads={len(unreachable)}')
    print(f'ends: artificial={len(artificial)} realOsmDeadEnds={len(real)} closures={len(closed)}')
    for row in artificial[:25]:
        print('  ARTIFICIAL', row)
    edges = np.concatenate([[0.0], np.array(sorted(mouth_s)), [course_s[-1]]])
    gaps = np.diff(edges)
    worst = np.argsort(-gaps)[:6]
    print(f'course={course_s[-1]:.0f}m mouths={len(mouth_s)} longestNoExit={[(round(edges[i]), round(edges[i + 1])) for i in worst]}')
    sys.exit(1 if artificial or unreachable else 0)


if __name__ == '__main__':
    main()
