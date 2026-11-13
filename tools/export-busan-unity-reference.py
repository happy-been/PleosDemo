"""Export OSM reference geometry to Unity's simple JSON schema (not game roads)."""
import json
import math
from pathlib import Path
from busan_reference_sources import load_reference

source = Path('docs/concepts/busan-major-road-geography.json')
data = load_reference()
origin_lon, origin_lat = 129.06, 35.12
radius = 6371000.0
features = []
for f in data['features']:
    tags = f['tags']
    category = 'coast' if tags.get('natural') == 'coastline' else 'tunnel' if tags.get('tunnel') not in (None, 'no') else 'bridge' if tags.get('bridge') not in (None, 'no') else 'road'
    points = [{'x': radius * math.radians(lon-origin_lon) * math.cos(math.radians(origin_lat)),
               'y': 0, 'z': radius * math.radians(lat-origin_lat)} for lon, lat in f['coordinates']]
    features.append({'osmId': str(f['id']), 'name': tags.get('name',''), 'category': category,
                     'layerTag': tags.get('layer',''), 'onewayTag': tags.get('oneway',''),
                     'lanesTag': tags.get('lanes',''), 'points': points})
out = Path('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanGeography.json')
out.parent.mkdir(parents=True, exist_ok=True)
export = {'originLongitude': origin_lon, 'originLatitude': origin_lat,
          'geometryInputFiles':data['geometryInputFiles'], 'supplementalWayIds':data['supplementalWayIds'],
          'projection': 'Local equirectangular metres, X east, Z north; not survey coordinates',
          'attribution': '© OpenStreetMap contributors | ODbL 1.0 | https://www.openstreetmap.org/copyright',
          'limitations': 'No measured heights or widths. No lane-level navigation. Source coverage gaps remain.',
          'features': features}
out.write_text(json.dumps(export, ensure_ascii=False, separators=(',',':')), encoding='utf-8')
assert features and len({f["osmId"] for f in features}) == len(features)
assert all(len(f['points']) >= 2 for f in features)
assert all(math.isfinite(p[k]) for f in features for p in f['points'] for k in ['x','y','z'])
print(f'Exported {len(features)} reference ways; all heights intentionally zero.')
