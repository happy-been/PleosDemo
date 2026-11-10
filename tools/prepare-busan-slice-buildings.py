"""Fetch real OSM building footprints for the demo slice and export to Unity.

Footprint shapes come from OpenStreetMap (ODbL, attribution preserved).
Heights use the height= or building:levels= tags when present; otherwise a
footprint-area heuristic marks the value as assumed. Buildings far from the
route are dropped except tall landmarks. Observation only; no imagery.
"""
import json
import math
import random
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'unity/InputProbe/Assets/BusanEnvironment/Editor/Data'
CACHE = ROOT / 'docs/concepts/busan-slice-buildings-osm.json'
OUT = DATA / 'BusanSliceBuildings.json'
ORIGIN_LON, ORIGIN_LAT, RADIUS = 129.06, 35.12, 6371000.0
NEAR_ROUTE = 350.0
LANDMARK_HEIGHT = 60.0
MARGIN = 0.006  # degrees, ~550 m


def project(lon, lat):
    return (RADIUS * math.radians(lon - ORIGIN_LON) * math.cos(math.radians(ORIGIN_LAT)),
            RADIUS * math.radians(lat - ORIGIN_LAT))


def unproject(x, z):
    return (ORIGIN_LON + math.degrees(x / (RADIUS * math.cos(math.radians(ORIGIN_LAT)))),
            ORIGIN_LAT + math.degrees(z / RADIUS))


def fetch(bbox):
    s, w, n, e = bbox
    query = f'[out:json][timeout:90];way["building"]({s},{w},{n},{e});out geom;'
    req = urllib.request.Request('https://overpass-api.de/api/interpreter',
                                 data=('data=' + urllib.parse.quote(query)).encode(),
                                 headers={'User-Agent': 'BusanMapResearch/1.0'})
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.loads(response.read())


def main():
    route = json.loads((DATA / 'BusanSliceRoute.json').read_text(encoding='utf-8'))
    terrain = json.loads((DATA / 'BusanTerrain.json').read_text())
    pts = [(p['x'], p['z']) for p in route['centerline']]

    lons, lats = zip(*[unproject(x, z) for x, z in pts])
    bbox = (min(lats) - MARGIN, min(lons) - MARGIN, max(lats) + MARGIN, max(lons) + MARGIN)

    if CACHE.exists():
        raw = json.loads(CACHE.read_text(encoding='utf-8'))
        if raw.get('bbox') != list(bbox):
            raw = None
    else:
        raw = None
    if raw is None:
        osm = fetch(bbox)
        raw = {'bbox': list(bbox), 'sourceUrl': 'https://overpass-api.de/api/interpreter',
               'attribution': '© OpenStreetMap contributors | ODbL 1.0 | openstreetmap.org/copyright',
               'timestamp': osm.get('osm3s', {}).get('timestamp_osm_base'),
               'elements': [e for e in osm.get('elements', []) if e.get('type') == 'way' and e.get('geometry')]}
        CACHE.write_text(json.dumps(raw, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    vertices, cols, rows = terrain['vertices'], terrain['columns'], terrain['rows']
    x0, z0 = vertices[0]['x'], vertices[0]['z']
    dx, dz = vertices[1]['x'] - x0, vertices[cols]['z'] - z0

    def ground(x, z):
        gx, gz = (x - x0) / dx, (z - z0) / dz
        c = max(0, min(cols - 2, int(gx)))
        r = max(0, min(rows - 2, int(gz)))
        tx = max(0.0, min(1.0, gx - c))
        tz = max(0.0, min(1.0, gz - r))
        return ((vertices[r * cols + c]['y'] * (1 - tx) + vertices[r * cols + c + 1]['y'] * tx) * (1 - tz)
                + (vertices[(r + 1) * cols + c]['y'] * (1 - tx) + vertices[(r + 1) * cols + c + 1]['y'] * tx) * tz)

    # Coarse route grid for distance checks.
    cells = {}
    for x, z in pts[::2]:
        cells.setdefault((int(x // 200), int(z // 200)), []).append((x, z))

    def route_distance(x, z):
        best = float('inf')
        cx, cz = int(x // 200), int(z // 200)
        for ox in range(-2, 3):
            for oz in range(-2, 3):
                for px, pz in cells.get((cx + ox, cz + oz), []):
                    best = min(best, math.hypot(px - x, pz - z))
        return best

    rnd = random.Random(20261109)
    buildings = []
    assumed = 0
    for way in raw['elements']:
        tags = way.get('tags', {})
        geometry = way['geometry']
        if len(geometry) < 4:
            continue
        ring = [project(g['lon'], g['lat']) for g in geometry]
        if ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) < 3:
            continue
        cx = sum(p[0] for p in ring) / len(ring)
        cz = sum(p[1] for p in ring) / len(ring)
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2

        height = None
        raw_height = tags.get('height') or tags.get('building:height')
        if raw_height:
            try:
                height = float(str(raw_height).replace('m', '').strip())
            except ValueError:
                height = None
        if height is None and tags.get('building:levels'):
            try:
                height = float(tags['building:levels']) * 3.1
            except ValueError:
                height = None
        if height is None:
            kind = tags.get('building', 'yes')
            if kind in ('apartments', 'hotel', 'commercial', 'office') and area > 350:
                height = 25 + rnd.random() * 35
            elif area > 900:
                height = 12 + rnd.random() * 10
            else:
                height = 7 + rnd.random() * 9
            assumed += 1

        distance = route_distance(cx, cz)
        if distance > NEAR_ROUTE and height < LANDMARK_HEIGHT:
            continue
        if distance > 1400:
            continue
        base = max(0.0, ground(cx, cz))
        if base < 0.8 and height < LANDMARK_HEIGHT:
            continue  # coarse DEM says water
        if area < 25:
            continue
        buildings.append({
            'h': round(height, 1),
            'b': round(base - 0.6, 2),
            'd': round(distance, 0),
            'p': [round(v, 2) for xy in ring for v in xy],  # flat x,z pairs for JsonUtility
        })

    out = {
        'attribution': raw['attribution'],
        'timestamp': raw.get('timestamp'),
        'note': 'Real OSM footprints; heights from tags where present, otherwise assumed.',
        'buildings': buildings,
    }
    OUT.write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
    tall = sum(1 for b in buildings if b['h'] >= 100)
    print(json.dumps({'fetched': len(raw['elements']), 'kept': len(buildings),
                      'assumedHeights': assumed, 'tall100m': tall,
                      'output': str(OUT.relative_to(ROOT))}))


if __name__ == '__main__':
    main()
