"""Provisional continuous tunnel centreline, not surveyed vertical alignment."""
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
geo={f['id']:f for f in read('docs/concepts/busan-major-road-geography.json')['features']}
boundaries=read('docs/busan-cheonma-tunnel-boundaries.json')['tagBoundaries']
anchors={r['nodeId']:r['adjacentDraftAnchor']['point'] for r in boundaries}
chains=[[795662495,666175300],[666175301,680031471]]
guides=[];checks=[]
for chain in chains:
    features=[geo[i] for i in chain]
    assert all(a['nodeIds'][-1]==b['nodeIds'][0] for a,b in zip(features,features[1:]))
    start=anchors[features[0]['nodeIds'][0]];end=anchors[features[-1]['nodeIds'][-1]]
    projected=[]
    for f in features:
        pts=[{'x':6371000*math.radians(lon-129.06)*math.cos(math.radians(35.12)),
              'z':6371000*math.radians(lat-35.12)} for lon,lat in f['coordinates']]
        projected.append(pts)
    lengths=[sum(math.hypot(b['x']-a['x'],b['z']-a['z']) for a,b in zip(pts,pts[1:])) for pts in projected]
    total=sum(lengths);offset=0;chain_guides=[]
    for f,pts,length in zip(features,projected,lengths):
        output=[];distance=offset
        for a,b in zip(pts,pts[1:]):
            run=math.hypot(b['x']-a['x'],b['z']-a['z']);steps=max(1,math.ceil(run/25))
            for k in range(steps):
                t=k/steps;fraction=(distance+t*run)/total
                output.append({'x':a['x']+t*(b['x']-a['x']),
                               'z':a['z']+t*(b['z']-a['z']),
                               'y':start['y']+fraction*(end['y']-start['y'])})
            distance+=run
        output.append({**pts[-1],'y':start['y']+((offset+length)/total)*(end['y']-start['y'])})
        chain_guides.append({'id':str(f['id']),'points':output})
        offset+=length
    chain_guides[0]['points'][0]=dict(start);chain_guides[-1]['points'][-1]=dict(end)
    for a,b in zip(chain_guides,chain_guides[1:]):
        gap=math.dist([a['points'][-1][k] for k in ('x','y','z')],[b['points'][0][k] for k in ('x','y','z')])
        assert gap<.001
    checks.append({'chain':chain,'planarLengthM':total,'draftAverageGradePercent':100*abs(end['y']-start['y'])/total,'endpointAnchorsMatchExactly':True})
    guides.extend(chain_guides)
result={'status':'provisional_not_surveyed_or_driveable','guides':guides,
        'assumption':'Linear elevation by cumulative plan distance between existing draft anchors; original sparse horizontal alignment retained.',
        'limitations':['No measured portal or internal alignment','No vertical curves, road width, tunnel shell, clearance or colliders','Not yet imported into Unity scene','Do not infer real tunnel grade from draft slope']}
(ROOT/'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanCheonmaTunnelDraft.json').write_text(json.dumps(result,separators=(',',':'))+'\n',encoding='utf-8')
(ROOT/'docs/busan-cheonma-draft-audit.json').write_text(json.dumps({'researchSection':107,'chains':checks,'guideCount':len(guides),'limitations':result['limitations']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(checks))
