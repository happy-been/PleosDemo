"""Cache bounded OSM extracts, keeping only major roads and coastline.

Run with an external cache directory. Successful areas are reused on rerun;
failed areas are reported, never silently presented as complete coverage.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET

AREAS = {
    'dadaepo': [128.945, 35.035, 129.005, 35.075],
    'west_link': [128.965, 35.075, 129.015, 35.105],
    'gamcheon_songdo': [129.005, 35.06, 129.035, 35.105],
    'seomyeon': [129.035, 35.135, 129.075, 35.175],
    'gwangalli_south': [129.09, 35.13, 129.14, 35.1525],
    'gwangalli_north': [129.09, 35.1525, 129.14, 35.175],
    'central_link': [129.035, 35.115, 129.075, 35.14],
    'haeundae': [129.14, 35.145, 129.195, 35.195],
    'hwangnyeong': [129.065, 35.145, 129.105, 35.185],
    'gamman': [129.09, 35.08, 129.125, 35.13],
    'yeongdo_south': [129.035, 35.035, 129.09, 35.075],
}

CLASSES = {'motorway','motorway_link','trunk','trunk_link','primary',
           'primary_link','secondary','secondary_link'}


def fetch(bounds):
    url = 'https://api.openstreetmap.org/api/0.6/map?bbox=' + ','.join(map(str, bounds))
    req = urllib.request.Request(url, headers={'User-Agent': 'BusanMapResearch/1.0'})
    with urllib.request.urlopen(req, timeout=35) as response:
        root = ET.fromstring(response.read())
    nodes = {n.attrib['id']: {'lat': float(n.attrib['lat']), 'lon': float(n.attrib['lon'])}
             for n in root.findall('node')}
    ways = []
    missing = []
    for way in root.findall('way'):
        tags = {t.attrib['k']: t.attrib['v'] for t in way.findall('tag')}
        named_core = tags.get('highway') in {'tertiary','tertiary_link','unclassified','residential','living_street','service'} and any(key in tags.get('name', '') for key in ['황령산', '송도해변로', '충무대로34번길'])
        if tags.get('highway') not in CLASSES and tags.get('natural') != 'coastline' and not named_core:
            continue
        refs = [n.attrib['ref'] for n in way.findall('nd')]
        if not all(n in nodes for n in refs):
            missing.append(way.attrib['id'])
            continue
        ways.append({'type': 'way', 'id': int(way.attrib['id']), 'tags': tags,
                     'nodeIds': refs, 'geometry': [nodes[n] for n in refs]})
    if not ways or missing:
        raise ValueError(f'Incomplete extract: ways={len(ways)}, missing={missing}')
    return {'sourceUrl': url, 'bounds': bounds, 'retrievedAt': datetime.now(timezone.utc).isoformat(),
            'elements': ways}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('cache', type=Path)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    results = []
    for name, bounds in AREAS.items():
        path = args.cache / f'osm-area-{name}.json'
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding='utf-8'))
                if data['bounds'] != bounds or not data.get('elements'):
                    raise ValueError('Cached extent mismatch')
            else:
                data = fetch(bounds)
                path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            results.append({'area': name, 'status': 'available', 'ways': len(data['elements']), 'file': str(path)})
        except Exception as ex:
            results.append({'area': name, 'status': 'failed', 'error': str(ex)})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    (args.cache / 'osm-fetch-status.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
