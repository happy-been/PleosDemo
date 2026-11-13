"""Road network for the Busan slice through SUMO netconvert: junction polygons with rounded corners, lanes, sidewalks,
crossings, walking areas and signal programs. Uses the same OSM cache and the same kept roads as prepare-busan-slice.py.
World x stays SUMO x, world z becomes SUMO y, world height becomes SUMO z, so the output needs no projection.

Run with the Python that has eclipse-sumo:  <venv>/Scripts/python tools/build-busan-sumo-net.py
Output: build/busan-sumo/busan.net.xml and the plain XML inputs next to it."""
import collections
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/busan-sumo'
DATA = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data'

_spec = importlib.util.spec_from_file_location('slice', ROOT / 'tools/prepare-busan-slice.py')
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)

KEEP_DISTANCE = 3.5   # an OSM segment belongs to the map when it lies this close to a road the slice generator kept

# lanes per direction, lane width, speed (m/s), priority, sidewalk width (0 = none)
CLASS_SPEC = {
    'trunk': (3, 3.5, 22.2, 10, 0.0),
    'trunk_link': (1, 3.8, 13.9, 8, 0.0),
    'primary': (2, 3.4, 16.7, 9, 3.2),
    'primary_link': (1, 3.6, 11.1, 7, 0.0),
    'secondary': (2, 3.3, 16.7, 8, 3.0),
    'secondary_link': (1, 3.6, 11.1, 7, 0.0),
    'tertiary': (1, 3.3, 13.9, 6, 2.6),
    'tertiary_link': (1, 3.4, 11.1, 5, 0.0),
    'unclassified': (1, 3.0, 11.1, 4, 1.8),
    # Korean residential back streets (이면도로, 6-8 m) have no raised sidewalk: the asphalt runs to the building fronts with
    # yellow edge lines (Kakao roadview, 광안동/민락동 2025-2026). A way tagged with a sidewalk keeps one.
    'residential': (1, 3.0, 8.3, 4, 0.0),
    'living_street': (1, 2.7, 5.6, 3, 0.0),
    'service': (1, 2.6, 5.6, 2, 0.0),
}
MAJOR = ('trunk_link', 'primary', 'primary_link', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link')


def densify(pts, step=1.0):
    out = []
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.dist(a, b) / step))
        for k in range(n):
            t = k / n
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    out.append(pts[-1])
    return out


def main():
    import json
    streets, ways, pos, *_rest = ps.load_inputs()
    terrain = _rest[2]
    dem = ps.Dem(terrain)
    net = json.loads((DATA / 'BusanSliceNetwork.json').read_text(encoding='utf-8'))
    route = json.loads((DATA / 'BusanSliceRoute.json').read_text(encoding='utf-8'))['points']

    course_edges = ps.build_course_edges(ways, pos)
    course_nodes = {a for a, _, _ in course_edges} | {b for _, b, _ in course_edges}
    course_pairs = {(a, b) if a < b else (b, a) for a, b, _ in course_edges}

    # roads the slice generator kept, in plan and with heights, also per OSM way (a divided road's two carriageways lie
    # 5-10 m from the single centre line the generator kept, so the selection is per way with a looser distance)
    net_xz, net_y = [], []
    way_pts = collections.defaultdict(list)
    for r in net['roads']:
        p = np.array(r['p']).reshape(-1, 3)
        xz = [(q[0], q[2]) for q in p]
        d = densify(xz)
        net_xz.extend(d)
        way_pts[r['way']].extend(d)
        cum = np.r_[0.0, np.cumsum(np.hypot(*np.diff(np.array(xz), axis=0).T))]
        dc = np.r_[0.0, np.cumsum(np.hypot(*np.diff(np.array(d), axis=0).T))]
        net_y.extend(np.interp(dc / max(dc[-1], 1e-6) * cum[-1], cum, p[:, 1]))
    net_tree, net_y = cKDTree(np.array(net_xz)), np.array(net_y)
    way_tree = {w: cKDTree(np.array(v)) for w, v in way_pts.items()}
    route_xz = np.array([(q['x'], q['z']) for q in route])
    route_tree, route_y = cKDTree(route_xz), np.array([q['y'] for q in route])
    route_el = np.array([q.get('el', 0) for q in route])

    def elevated_course(n):
        return bool(route_el[route_tree.query(pos[n])[1]])

    def height(n):
        if n in course_nodes:
            return float(route_y[route_tree.query(pos[n])[1]])
        d, i = net_tree.query(pos[n])
        if d < 12.0:
            return float(net_y[i])
        return float(max(dem(*pos[n]), 0.0)) + ps.ROAD_OFFSET

    # segments of the kept network: the course (minus its elevated part, which stays the old viaduct ribbon) and every
    # OSM segment of a kept way that lies near what was kept of that way; other ways only when they hug a kept road
    segs = {}
    stats = collections.Counter()
    for w in ways.values():
        if ps.usable_way(w) is None and w['id'] not in {e for _, _, e in course_edges}:
            continue
        nd = w['nodes']
        wt = way_tree.get(w['id'])
        for a, b in zip(nd, nd[1:]):
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            if key in course_pairs:
                if elevated_course(a) and elevated_course(b):
                    stats['elevatedCourseSkipped'] += 1
                    continue
                segs[key] = w
                stats['course'] += 1
                continue
            mid = ((pos[a][0] + pos[b][0]) / 2, (pos[a][1] + pos[b][1]) / 2)
            if wt is not None and wt.query(mid)[0] <= 14.0:
                segs[key] = w
                stats['keptWay'] += 1
            elif net_tree.query(mid)[0] <= KEEP_DISTANCE and net_tree.query(pos[a])[0] <= KEEP_DISTANCE * 2 and net_tree.query(pos[b])[0] <= KEEP_DISTANCE * 2:
                segs[key] = w
                stats['nearKept'] += 1
    print('SELECT', dict(stats))
    neighbours = collections.defaultdict(set)
    for a, b in segs:
        neighbours[a].add(b)
        neighbours[b].add(a)

    # one SUMO edge per run of a way between nodes that are shared with another run
    junction = {n for n, v in neighbours.items() if len(v) != 2}
    way_of_node = collections.defaultdict(set)
    for (a, b), w in segs.items():
        way_of_node[a].add(w['id'])
        way_of_node[b].add(w['id'])
    junction |= {n for n, v in way_of_node.items() if len(v) > 1}

    runs = []
    for w in ways.values():
        nd = w['nodes']
        cur = []
        for a, b in zip(nd, nd[1:]):
            key = (a, b) if a < b else (b, a)
            if a == b:
                continue
            if segs.get(key) is not w:
                if len(cur) > 1:
                    runs.append((w, cur))
                cur = []
                continue
            if not cur:
                cur = [a]
            cur.append(b)
            if b in junction:
                runs.append((w, cur))
                cur = []
        if len(cur) > 1:
            runs.append((w, cur))

    # ---- stitch: OSM often stops a side road or alley at the kerb of a larger road without a shared node; SUMO then kept it a
    # dead end and the larger road's sidewalk and kerb ran across its mouth. Such an end, facing another road within reach, is
    # joined to it at the foot of the perpendicular, which becomes a junction (the other road is split there).
    forced_h = {}
    end_count = collections.Counter()
    interior = set()
    for w, run in runs:
        end_count[run[0]] += 1
        end_count[run[-1]] += 1
        interior.update(run[1:-1])
    seg_list = [(ri, si) for ri, (w, run) in enumerate(runs) for si in range(len(run) - 1)]
    seg_mid = np.array([((pos[runs[ri][1][si]][0] + pos[runs[ri][1][si + 1]][0]) / 2, (pos[runs[ri][1][si]][1] + pos[runs[ri][1][si + 1]][1]) / 2) for ri, si in seg_list])
    seg_tree = cKDTree(seg_mid)
    owner_of_end = {}
    for ri, (w, run) in enumerate(runs):
        owner_of_end.setdefault(run[0], ri)
        owner_of_end.setdefault(run[-1], ri)
    course_run = [sum(1 for a, b in zip(run, run[1:]) if ((a, b) if a < b else (b, a)) in course_pairs) * 2 > len(run) - 1 for w, run in runs]
    hcache = {}

    def hh(n):
        if n not in hcache:
            hcache[n] = forced_h.get(n, height(n))
        return hcache[n]
    splits = collections.defaultdict(list)
    connectors = []
    next_id = 9_000_000_000_000
    for n, c in end_count.items():
        if c != 1 or n in interior:
            continue
        ri_own = owner_of_end[n]
        w_own, run_own = runs[ri_own]
        prev = run_own[1] if run_own[0] == n else run_own[-2]
        ox, oz = pos[n][0] - pos[prev][0], pos[n][1] - pos[prev][1]
        ol = math.hypot(ox, oz) or 1
        ox, oz = ox / ol, oz / ol
        best = None
        for k in seg_tree.query_ball_point(pos[n], 70.0):
            ri, si = seg_list[k]
            if ri == ri_own:
                continue
            a, b = runs[ri][1][si], runs[ri][1][si + 1]
            if n in (a, b):
                continue
            ax, az = pos[a]; bx, bz = pos[b]
            dx, dz = bx - ax, bz - az
            L2 = dx * dx + dz * dz
            if L2 < 1e-6:
                continue
            t = max(0.0, min(1.0, ((pos[n][0] - ax) * dx + (pos[n][1] - az) * dz) / L2))
            qx, qz = ax + dx * t, az + dz * t
            d = math.hypot(qx - pos[n][0], qz - pos[n][1])
            reach = 12.0 if course_run[ri] else 9.0
            if d > reach:
                continue
            if d > 2.0 and ((qx - pos[n][0]) * ox + (qz - pos[n][1]) * oz) / d < 0.5:
                continue   # the other road is beside or behind this end, not ahead of it
            qh = hh(a) + (hh(b) - hh(a)) * t
            if abs(qh - hh(n)) > 3.0:
                continue   # a different level (overpass, embankment)
            if best is None or d < best[0]:
                best = (d, ri, si, t, (qx, qz), qh)
        if best is None:
            continue
        d, ri, si, t, q, qh = best
        if t < 0.05 or t > 0.95:
            nid = runs[ri][1][si] if t < 0.5 else runs[ri][1][si + 1]   # close to an existing vertex: use it
        else:
            nid = next_id
            next_id += 1
            pos[nid] = q
            forced_h[nid] = qh
            splits[ri].append((si, t, nid))
        if d > 0.3:
            connectors.append((w_own, [n, nid]))
        stats['stitched'] += 1
    # split the target runs at their new nodes (and at reused vertices, which must become run ends)
    reuse = {nid for _, (n, nid) in connectors if nid < 9_000_000_000_000} if connectors else set()
    new_runs = []
    for ri, (w, run) in enumerate(runs):
        nodes = list(run)
        for si, t, nid in sorted(splits.get(ri, []), key=lambda q: (q[0], q[1]), reverse=True):
            nodes.insert(si + 1, nid)
        if course_run[ri]:   # the split pieces of a course run stay course (designed width)
            for x, y in zip(nodes, nodes[1:]):
                if x >= 9_000_000_000_000 or y >= 9_000_000_000_000:
                    course_pairs.add((x, y) if x < y else (y, x))
        cut = {nid for _, _, nid in splits.get(ri, [])} | (reuse & set(nodes[1:-1]))
        piece = [nodes[0]]
        for x in nodes[1:]:
            piece.append(x)
            if x in cut:
                new_runs.append((w, piece))
                piece = [x]
        if len(piece) > 1:
            new_runs.append((w, piece))
    runs = new_runs + connectors
    print('STITCH', stats['stitched'], 'connectors', len(connectors), 'splitRuns', len(splits))

    # nodes: signal on real crossings of larger roads
    arms = collections.defaultdict(list)
    for w, run in runs:
        arms[run[0]].append(w['tags'].get('highway'))
        arms[run[-1]].append(w['tags'].get('highway'))
    used = set()
    nodes_xml, edges_xml, signals = [], [], 0
    h = {}
    for w, run in runs:
        for n in run:
            if n not in h:
                h[n] = forced_h.get(n) if n in forced_h else height(n)
    for w, run in runs:
        used.update((run[0], run[-1]))
    for n in sorted(used):
        x, z = pos[n]
        hw = arms[n]
        major = sum(1 for a in hw if a in MAJOR)
        elevated = n in course_nodes and float(route_y[route_tree.query(pos[n])[1]]) - (float(max(dem(x, z), 0.0)) + ps.ROAD_OFFSET) > ps.ELEVATED
        signal = not elevated and ((len(hw) >= 4 and major >= 2) or (len(hw) == 3 and major == 3))
        signals += signal
        nodes_xml.append(f'  <node id="n{n}" x="{x:.2f}" y="{z:.2f}" z="{h[n]:.2f}" type="{"traffic_light" if signal else "priority"}"/>')

    count = collections.Counter()
    for w, run in runs:
        t = w['tags']
        hw = t.get('highway')
        lanes_dir, lane_w, speed, prio, side = CLASS_SPEC.get(hw, CLASS_SPEC['residential'])
        oneway = t.get('oneway') in ('yes', '1', 'true')
        reverse_only = t.get('oneway') == '-1'
        if t.get('lanes', '').isdigit():
            total = int(t['lanes'])
            lanes_dir = max(1, total if oneway or reverse_only else (total + 1) // 2)
        if hw == 'residential' and t.get('sidewalk') in ('both', 'left', 'right', 'yes'):
            side = 1.8
        if t.get('sidewalk') == 'no' or t.get('bridge') not in (None, 'no'):
            side = 0.0
        if hw == 'service' and oneway:
            lane_w = 3.2
        # the course keeps the designed width and lane count of the route (traffic and the player's lane are placed by them)
        on_course = sum(1 for a, b in zip(run, run[1:]) if ((a, b) if a < b else (b, a)) in course_pairs) * 2 > len(run) - 1
        if on_course:
            mids = [((pos[a][0] + pos[b][0]) / 2, (pos[a][1] + pos[b][1]) / 2) for a, b in zip(run, run[1:])]
            idxs = [route_tree.query(m)[1] for m in mids]
            # lane count from the designed width (most course ways have no OSM lanes tag, which made a 14 m road 8.4 m wide)
            rw = float(np.median([route[i]['w'] for i in idxs]))
            if oneway or reverse_only:
                lanes_dir = max(1, min(int(round(rw / 3.6)), 5))
                lane_w = rw / lanes_dir
            else:
                lanes_dir = max(1, min(int(round(rw / 2 / 3.6)), 4))
                lane_w = rw / 2 / lanes_dir
            lane_w = min(max(lane_w, 3.0), 4.5)
            if not side and route[idxs[len(idxs) // 2]].get('k', 0) in (0, 3):
                side = 3.2
            stats['courseRuns'] += 1
        shape = [f'{pos[n][0]:.2f},{pos[n][1]:.2f},{h[n]:.2f}' for n in run]
        base = f'numLanes="{lanes_dir}" width="{lane_w:.2f}" speed="{speed:.1f}" priority="{prio}"'
        if side > 0:
            base += f' sidewalkWidth="{side:.1f}"'
        name = quoteattr(t.get('name') or f'way{w["id"]}')   # an empty name attribute is an error in netconvert
        idx = len(edges_xml)
        if oneway or reverse_only:
            seq, sh = (run, shape) if oneway else (run[::-1], shape[::-1])
            edges_xml.append(f'  <edge id="e{idx}" from="n{seq[0]}" to="n{seq[-1]}" {base} spreadType="center" name={name} shape="{" ".join(sh)}"/>')
        else:
            edges_xml.append(f'  <edge id="e{idx}" from="n{run[0]}" to="n{run[-1]}" {base} spreadType="roadCenter" name={name} shape="{" ".join(shape)}"/>')
            edges_xml.append(f'  <edge id="e{idx}r" from="n{run[-1]}" to="n{run[0]}" {base} spreadType="roadCenter" name={name} shape="{" ".join(shape[::-1])}"/>')
        count[hw] += 1

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'busan.nod.xml').write_text('<nodes>\n' + '\n'.join(nodes_xml) + '\n</nodes>\n', encoding='utf-8')
    (OUT / 'busan.edg.xml').write_text('<edges>\n' + '\n'.join(edges_xml) + '\n</edges>\n', encoding='utf-8')
    print(f'INPUT kept segments={len(segs)} nodes={len(nodes_xml)} edges={len(edges_xml)} signalNodes={signals} runs by class={dict(count)} courseRuns={stats["courseRuns"]}')

    # netconvert quits with "unknown error" when SUMO_HOME has non-ASCII characters (a Korean user name): set
    # BUSAN_SUMO_HOME to a copy of the package's sumo folder on an ASCII path.
    home = os.environ.get('BUSAN_SUMO_HOME')
    if not home:
        import sumo
        home = sumo.SUMO_HOME
    home = Path(home)
    if not str(home).isascii():
        sys.exit(f'SUMO_HOME {home} has non-ASCII characters; copy it to an ASCII path and set BUSAN_SUMO_HOME')
    env = dict(os.environ, SUMO_HOME=str(home))
    cmd = [str(home / 'bin/netconvert'),
           '--node-files', str(OUT / 'busan.nod.xml'), '--edge-files', str(OUT / 'busan.edg.xml'),
           '--output-file', str(OUT / 'busan.net.xml'),
           '--offset.disable-normalization', 'true',
           '--geometry.remove', 'true',
           '--junctions.join', 'true', '--junctions.join-dist', '7',
           '--junctions.corner-detail', '8', '--junctions.internal-link-detail', '8',
           '--default.junctions.radius', '6',
           '--crossings.guess', 'true', '--walkingareas', 'true',
           '--tls.join', 'true', '--tls.cycle.time', '70',
           '--no-turnarounds.except-deadend', 'true',
           '--error-log', str(OUT / 'netconvert.log'), '--no-warnings', 'false']
    run = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
    print('netconvert exit', run.returncode)
    print((run.stdout or '')[-600:])
    if run.returncode != 0:
        print((run.stderr or '')[-1500:])
        sys.exit(run.returncode)


if __name__ == '__main__':
    main()
