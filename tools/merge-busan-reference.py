"""Merge successful bounded extracts by OSM way ID, preserving provenance."""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('cache', type=Path)
args = parser.parse_args()
status = json.loads((args.cache / 'osm-fetch-status.json').read_text(encoding='utf-8'))
if any(s['status'] != 'available' for s in status):
    raise ValueError('Resolve failed areas before publishing a combined reference')
paths = [args.cache / 'osm-harbor-roads-coast.json'] + [Path(s['file']) for s in status]
ways, areas, conflicts = {}, [], []
for path in paths:
    data = json.loads(path.read_text(encoding='utf-8'))
    areas.append({'file': path.name, 'bounds': data['bounds'], 'url': data['sourceUrl'],
                  'retrievedAt': data.get('retrievedAt'), 'wayCount': len(data['elements'])})
    for way in data['elements']:
        old = ways.get(way['id'])
        if old and old['geometry'] != way['geometry']:
            conflicts.append(way['id'])
        ways[way['id']] = way
if conflicts:
    raise ValueError(f'Conflicting geometry must be reviewed: {conflicts}')
vehicle_classes={'motorway','motorway_link','trunk','trunk_link','primary','primary_link',
                 'secondary','secondary_link','tertiary','tertiary_link','unclassified','residential','living_street','service'}
excluded=[]
for ident, way in list(ways.items()):
    tags=way['tags']
    if tags.get('natural')=='coastline':
        continue
    access=next((tags[k] for k in ['motorcar','motor_vehicle','vehicle','access'] if k in tags),None)
    reason=None
    if tags.get('highway') not in vehicle_classes or tags.get('area')=='yes':
        reason='Not a supported vehicle-road line (path, pedestrian area, track or non-road feature)'
    elif access in {'no','private','customers','delivery','permit'}:
        reason='Restricted access tag; not included in general through-road reference'
    if reason:
        excluded.append({'id':ident,'tags':tags,'reason':reason})
        del ways[ident]
combined = {
    'elements': list(ways.values()), 'sourceUrl': 'https://api.openstreetmap.org/api/0.6/map',
    'sourceAreas': areas, 'bounds': [128.945, 35.035, 129.195, 35.195],
    'coverageNote': f'{len(areas)} bounded extracts around selected map regions; '
                    'not gap-free coverage. Only major roads, selected named access roads '
                    'and coastline. Elevations omitted.',
    'geometryConflicts': conflicts,
    'excludedFromVehicleReference':excluded,
}
out = args.cache / 'osm-busan-selected-corridors.json'
out.write_text(json.dumps(combined, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'areas': len(areas), 'uniqueWays': len(ways), 'geometryConflicts': len(conflicts), 'excludedNonThroughRoads':len(excluded)}))
