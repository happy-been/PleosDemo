"""Flag DEM-draped road reference grades; never treat these as measured road grades."""
import json
import math
from pathlib import Path
from busan_reference_sources import load_reference

ROOT = Path(__file__).resolve().parents[1]
source = {str(f['id']): f for f in load_reference()['features']}
terrain = json.loads((ROOT/'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanTerrain.json').read_text(encoding='utf-8'))
reports = []
for guide in terrain['guides']:
    feature = source[guide['id']]
    if guide.get('coast') or not feature['tags'].get('highway'):
        continue
    segments = []
    for a,b in zip(guide['points'], guide['points'][1:]):
        length = math.hypot(b['x']-a['x'], b['z']-a['z'])
        if length < 1:
            continue
        x=(a['x']+b['x'])/2; z=(a['z']+b['z'])/2
        midpoint=[129.06+math.degrees(x/(6371000*math.cos(math.radians(35.12)))),
                  35.12+math.degrees(z/6371000)]
        segments.append({'lengthM':length, 'gradePercent':100*abs(b['y']-a['y'])/length,
                         'start':a, 'end':b, 'midpointLonLat':midpoint})
    if not segments:
        continue
    reports.append({'wayId':int(guide['id']), 'name':feature['tags'].get('name',''),
                    'highway':feature['tags']['highway'],
                    'maxGradePercent':max(s['gradePercent'] for s in segments),
                    'lengthAbove15PercentM':sum(s['lengthM'] for s in segments if s['gradePercent']>15),
                    'steepestSegment':max(segments,key=lambda s:s['gradePercent'])})
reports.sort(key=lambda r:r['maxGradePercent'],reverse=True)
focus=[r for r in reports if r['name'] in ['충무대로','구덕로','자갈치로']]
report={'status':'DEM_reference_quality_flags_not_measured_road_slopes',
        'researchSection':96, 'roadWayCount':len(reports),
        'flagThresholdPercent':15, 'flaggedWayCount':sum(r['maxGradePercent']>15 for r in reports),
        'thresholdMeaning':'Review triage only, not a road-design or legal maximum',
        'focusWays':focus,'steepestWays':reports[:40],
        'limitations':['DEM heights may reflect adjacent slopes or structures rather than road decks.',
                      'No automatic smoothing or actual-road grade inference.',
                      'Segments shorter than 1m excluded to avoid rounding-dominated ratios.',
                      'Bridges and tunnels excluded by the terrain input; this is not full-route validation.']}
(ROOT/'docs/busan-ground-grade-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'roadWayCount':len(reports),'flaggedWayCount':report['flaggedWayCount'],
                  'focus':[{k:r[k] for k in ['wayId','name','maxGradePercent']} for r in focus]},ensure_ascii=False))
