"""Compare sampled guide elevations at every shared source node of selected bridges."""
import json
import math
from pathlib import Path
from busan_reference_sources import load_reference

ROOT=Path(__file__).resolve().parents[1]
def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))
selected=set(read('docs/busan-namhang-endpoint-audit.json')['selectedBridgeWays'])
geo={str(f['id']):f for f in load_reference()['features'] if f['tags'].get('highway')}
guides={str(f['id']):f for f in read('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanTerrain.json')['guides']}
guides.update({str(f['id']):f for f in read('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanBridgeDraft.json')['guides']})
membership={}
for wid,f in geo.items():
    for i,(node,coord) in enumerate(zip(f['nodeIds'],f['coordinates'])):
        membership.setdefault(node,[]).append((wid,i,coord))
checks=[];missing=[]
for node,items in membership.items():
    if len(items)<2 or not any(wid in selected for wid,_,_ in items):continue
    samples=[]
    for wid,i,(lon,lat) in items:
        if wid not in guides:
            missing.append({'nodeId':node,'wayId':wid,'reason':'No ground/bridge guide; may be tunnel'})
            continue
        x=6371000*math.radians(lon-129.06)*math.cos(math.radians(35.12))
        z=6371000*math.radians(lat-35.12)
        nearest=min(guides[wid]['points'],key=lambda p:math.hypot(p['x']-x,p['z']-z))
        error=math.hypot(nearest['x']-x,nearest['z']-z)
        if error>.01:
            missing.append({'nodeId':node,'wayId':wid,'reason':'Source node not sampled within 1cm','errorM':error})
            continue
        samples.append({'wayId':wid,'sourceNodeIndex':i,'interior':i not in (0,len(geo[wid]['nodeIds'])-1),'point':nearest})
    for i,a in enumerate(samples):
        for b in samples[i+1:]:
            if a['wayId']==b['wayId'] or not ({a['wayId'],b['wayId']}&selected):continue
            gap=math.dist([a['point'][k] for k in ('x','y','z')],[b['point'][k] for k in ('x','y','z')])
            checks.append({'nodeId':node,'a':a,'b':b,'gapM':gap,'hasInteriorNode':a['interior'] or b['interior']})
report={'researchSection':103,'status':'reference_node_continuity_only','joins':checks,'unmatched':missing,
        'gapsOverOneCentimetre':[r for r in checks if r['gapM']>.01],
        'limitations':['Shared source nodes are candidate connections, not legal turn proof.','Actual road heights, lane surfaces and vehicle collisions not checked.','Unknown and unmatched samples remain unverified.']}
(ROOT/'docs/busan-namhang-all-joins-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'joins':len(checks),'interiorJoins':sum(r['hasInteriorNode'] for r in checks),'unmatched':missing,'gaps':report['gapsOverOneCentimetre']},ensure_ascii=False))
