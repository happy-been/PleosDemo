"""Fetch beach/water/park/wood polygons for the demo slice (OSM, ODbL) with retries and a mirror."""
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STREETS = ROOT / 'docs/concepts/busan-slice-streets-osm.json'
OUT = ROOT / 'docs/concepts/busan-slice-landcover-osm.json'
SERVERS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter']


def main():
    if OUT.exists():
        print('cached', OUT)
        return
    s, w, n, e = json.loads(STREETS.read_text(encoding='utf-8'))['bbox']
    bb = f'({s},{w},{n},{e})'
    query = ('[out:json][timeout:120];('
             f'way["natural"~"^(beach|water|sand|wood)$"]{bb};'
             f'way["leisure"~"^(park|pitch|garden|playground)$"]{bb};'
             f'way["landuse"~"^(grass|forest|recreation_ground|port|cemetery)$"]{bb};'
             f'way["waterway"="river"]{bb};'
             ');out geom;')
    last = None
    for attempt in range(6):
        server = SERVERS[attempt % len(SERVERS)]
        try:
            req = urllib.request.Request(server, data=('data=' + urllib.parse.quote(query)).encode(),
                                         headers={'User-Agent': 'BusanMapResearch/1.0'})
            data = json.loads(urllib.request.urlopen(req, timeout=180).read())
            keep = [x for x in data['elements'] if x.get('type') == 'way' and x.get('geometry')]
            OUT.write_text(json.dumps({'bbox': [s, w, n, e], 'sourceUrl': server,
                                       'attribution': '© OpenStreetMap contributors | ODbL 1.0',
                                       'elements': keep}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            print('ok', server, len(keep), 'ways')
            return
        except Exception as ex:  # noqa: BLE001
            last = ex
            print('retry', attempt, server, ex, file=sys.stderr)
            time.sleep(4 * (attempt + 1))
    raise SystemExit(f'landcover fetch failed: {last}')


if __name__ == '__main__':
    main()
