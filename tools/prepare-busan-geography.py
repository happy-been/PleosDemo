"""Convert a bounded public OSM extract to a review map and provenance data.

No street-view imagery is downloaded. OSM geometry is a secondary reference,
not proof of current lane access or elevation. Requires matplotlib.
"""
import argparse
import collections
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.font_manager import FontProperties


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('--output', type=Path, default=Path('docs/concepts'))
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding='utf-8-sig'))
    if data.get('remark'):
        raise ValueError(data['remark'])
    features = []
    for way in data['elements']:
        geo = way.get('geometry', [])
        if way.get('type') != 'way' or len(geo) < 2:
            continue
        if any('lat' not in p or 'lon' not in p for p in geo):
            raise ValueError(f"Incomplete geometry: {way['id']}")
        features.append({'id': way['id'], 'nodeIds': way.get('nodeIds'), 'tags': way.get('tags', {}),
                         'coordinates': [[p['lon'], p['lat']] for p in geo]})
    if not features:
        raise ValueError('No usable geometry')
    args.output.mkdir(parents=True, exist_ok=True)
    derived = {'source': 'OpenStreetMap contributors',
               'sourceUrl': data.get('sourceUrl', 'https://overpass-api.de/'),
               'license': 'ODbL-1.0',
               'licenseUrl': 'https://opendatacommons.org/licenses/odbl/1-0/',
               'attributionUrl': 'https://www.openstreetmap.org/copyright',
               'timestamp': data.get('osm3s', {}).get('timestamp_osm_base'),
               'coordinateSystem': 'WGS84 longitude, latitude',
               'sourceAreas': data.get('sourceAreas', []),
               'coverageNote': data.get('coverageNote', 'Bounded extract; not whole-city coverage'),
               'excludedFromVehicleReference': data.get('excludedFromVehicleReference', []),
               'boundsRequested': data.get('bounds', [128.945, 35.035, 129.195, 35.205]),
               'limitations': ['OSM tags are not verified traffic rules',
                              'No elevations; layer is not a height in metres',
                              'Minor roads omitted; selected ways may extend beyond bounds',
                              'Not a verified navigable route graph'],
               'features': features}
    (args.output / 'busan-major-road-geography.json').write_text(
        json.dumps(derived, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    colors = {'coast': '#75d5df', 'bridge': '#ffcf67', 'tunnel': '#bd9fff', 'road': '#ccd8e2'}
    groups = collections.defaultdict(list)
    for f in features:
        t = f['tags']
        group = 'coast' if t.get('natural') == 'coastline' else 'tunnel' if t.get('tunnel') not in (None, 'no') else 'bridge' if t.get('bridge') not in (None, 'no') else 'road'
        groups[group].append(f['coordinates'])
    fig, ax = plt.subplots(figsize=(16, 12), facecolor='#122631')
    ax.set_facecolor('#122631')
    for group in ['road', 'tunnel', 'bridge', 'coast']:
        ax.add_collection(LineCollection(groups[group], colors=colors[group], linewidths=1.1 if group == 'road' else 1.6, label=group))
    font_path = Path('C:/Windows/Fonts/malgun.ttf')
    font = FontProperties(fname=str(font_path), size=10) if font_path.exists() else None
    for name in ['광안대교', '광안대로', '부산항대교', '부산항대교접속고가도로', '남항대교', '중앙대로', '해운대해변로', '다대로', '충무대로', '황령산로']:
        matches = [f for f in features if f['tags'].get('name') == name]
        if matches:
            f = max(matches, key=lambda v: len(v['coordinates']))
            x, y = f['coordinates'][len(f['coordinates']) // 2]
            ax.annotate(name, (x, y), xytext=(8, 8), textcoords='offset points',
                        color='white', fontproperties=font,
                        bbox={'facecolor': '#122631', 'alpha': .8, 'edgecolor': 'none'})
    west, south, east, north = derived['boundsRequested']
    ax.set_xlim(west, east); ax.set_ylim(south, north)
    ax.set_aspect(1 / math.cos(math.radians(35.12)))
    ax.tick_params(colors='#a8bdc9'); ax.ticklabel_format(useOffset=False, style='plain'); ax.grid(alpha=.1)
    ax.set_title('BUSAN | Major-road & coastline reference\nPublic geometry; lane access and elevations require verification', color='white', pad=16)
    ax.legend(loc='upper left', facecolor='#122631', labelcolor='white')
    fig.text(.12, .035, '© OpenStreetMap contributors | ODbL 1.0 | openstreetmap.org/copyright', color='#bdccd5', fontsize=10)
    fig.savefig(args.output / 'busan-major-road-reference.png', dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    summary = {'features': len(features), 'groups': {k: len(v) for k,v in groups.items()},
               'namedWays': dict(collections.Counter(f['tags'].get('name', '(unnamed)') for f in features))}
    (args.output / 'busan-geography-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k != 'namedWays'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
