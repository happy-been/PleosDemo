"""Generate explicitly provisional bridge elevations on source-node topology.

These heights are design assumptions for review, NOT survey results. Source
layer tags never become metres. No colliders or navigation are produced.
"""
import collections
import json
import math
from pathlib import Path

geo=json.loads(Path('docs/concepts/busan-major-road-geography.json').read_text(encoding='utf-8'))
terrain=json.loads(Path('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanTerrain.json').read_text())
lookup={f['id']:f for f in geo['features']}
bridges=[f for f in geo['features'] if f['tags'].get('bridge') not in (None,'no')]
positions={};adj=collections.defaultdict(dict);ground_nodes=set()
for f in geo['features']:
    if not f.get('nodeIds') or not f['tags'].get('highway'):continue
    for n,p in zip(f['nodeIds'],f['coordinates']):positions[n]=p
    if f['tags'].get('bridge') in (None,'no') and f['tags'].get('tunnel') in (None,'no'):
        ground_nodes.update(f['nodeIds'])
def project(p,y=0):return {'x':6371000*math.radians(p[0]-129.06)*math.cos(math.radians(35.12)),'y':y,'z':6371000*math.radians(p[1]-35.12)}
vertices=terrain['vertices'];cols=terrain['columns'];rows=terrain['rows']
x0=vertices[0]['x'];z0=vertices[0]['z'];dx=vertices[1]['x']-x0;dz=vertices[cols]['z']-z0
def ground(p):
    q=project(p);x=(q['x']-x0)/dx;z=(q['z']-z0)/dz
    c=max(0,min(cols-2,int(x)));r=max(0,min(rows-2,int(z)));tx=max(0,min(1,x-c));tz=max(0,min(1,z-r))
    h=(vertices[r*cols+c]['y']*(1-tx)+vertices[r*cols+c+1]['y']*tx)*(1-tz)+(vertices[(r+1)*cols+c]['y']*(1-tx)+vertices[(r+1)*cols+c+1]['y']*tx)*tz
    return max(0,h)+3
for f in bridges:
    for a,b in zip(f['nodeIds'],f['nodeIds'][1:]):
        pa=project(positions[a]);pb=project(positions[b]);dist=math.hypot(pa['x']-pb['x'],pa['z']-pb['z'])
        if dist>.001:adj[a][b]=dist;adj[b][a]=dist
# Use the already exported ground endpoints at shared source nodes. Re-sampling
# the coarser display grid can otherwise introduce a step at the same node.
ground_endpoint_heights={}
for guide in terrain['guides']:
    f=lookup.get(int(guide['id']))
    if not f or not f.get('nodeIds') or not f['tags'].get('highway'):continue
    for n,p in [(f['nodeIds'][0],guide['points'][0]),(f['nodeIds'][-1],guide['points'][-1])]:
        if n in ground_endpoint_heights and abs(ground_endpoint_heights[n]-p['y'])>.001:
            raise ValueError('Conflicting exported ground endpoint heights')
        ground_endpoint_heights[n]=p['y']
fixed={n:ground_endpoint_heights.get(n,ground(positions[n])) for n in adj if n in ground_nodes}
anchors=[]
def anchor(node,height,reason):
    if node in ground_nodes:return
    fixed[node]=height;anchors.append({'nodeId':node,'assumedHeightMetres':height,'reason':reason})
# Deliberate review parameters, not measured heights.
for ident,height in [(580959059,65),(580959066,59)]:
    for n in lookup[ident]['nodeIds']:anchor(n,height,'Gwangan draft deck separation; unverified')
for ident in [726084113,726084114]:
    for n in lookup[ident]['nodeIds'][1:-1]:anchor(n,70,'Harbor draft deck; NOT the documented 63m underside clearance')
for f in bridges:
    if f['tags'].get('name') in ['영도고가교','남항대교']:
        anchor(f['nodeIds'][len(f['nodeIds'])//2],30,'Yeongdo/Namhang draft corridor height; unverified')
unanchored=set();seen=set()
for start in adj:
    if start in seen:continue
    stack=[start];group=set();seen.add(start)
    while stack:
        n=stack.pop();group.add(n)
        for m in adj[n]:
            if m not in seen:seen.add(m);stack.append(m)
    if not group.intersection(fixed):unanchored.update(group)
heights={n:fixed.get(n,max(ground(positions[n]),15)) for n in adj if n not in unanchored}
unknown=[n for n in heights if n not in fixed]
delta=0
for iteration in range(2500):
    delta=0
    for n in unknown:
        neighbours=adj[n];v=sum(heights[m]/distance for m,distance in neighbours.items())/sum(1/d for d in neighbours.values())
        delta=max(delta,abs(v-heights[n]));heights[n]=v
    if delta<.001:break
output=[];max_grade=0;skipped=[]
observed_single={800579304,705053184,705053185}
for f in bridges:
    if any(n not in heights for n in f['nodeIds']):skipped.append(f['id']);continue
    points=[project(positions[n],heights[n]) for n in f['nodeIds']]
    for a,b in zip(points,points[1:]):
        distance=math.hypot(b['x']-a['x'],b['z']-a['z'])
        if distance>0:max_grade=max(max_grade,abs(b['y']-a['y'])/distance)
    output.append({'id':str(f['id']),'coast':False,'displayWidth':6 if f['id'] in observed_single else 14,'points':points})
draft={'guides':output}
Path('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanBridgeDraft.json').write_text(json.dumps(draft,separators=(',',':')),encoding='utf-8')
report={'status':'provisional_vertical_review_not_surveyed','wayCount':len(output),'skippedUnanchoredWayIds':skipped,
        'heightAnchors':anchors,'sharedNodeHeightContinuity':True,'iterationCount':iteration+1,'lastIterationDeltaMetres':delta,
        'maximumDraftSegmentGrade':max_grade,'rampMergeDraftHeightMetres':heights.get('6622062784'),
        'limitations':['All bridge elevations are draft assumptions, not measurements','Shared source node height only; road cross-section joins not validated','No terrain/structure clearance checks','Display widths are not surveyed widths','No colliders or vehicle use','Ground endpoints sampled from coarse DEM','Unanchored components omitted']}
Path('docs/concepts/busan-bridge-draft-provenance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:report[k] for k in ['wayCount','iterationCount','lastIterationDeltaMetres','maximumDraftSegmentGrade','rampMergeDraftHeightMetres']}))
