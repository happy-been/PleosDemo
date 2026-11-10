"""Candidate topology audit using shared OSM node IDs, never screen intersections.

Not a routing engine: turn restrictions, lane connectors and current rules are
not verified. Missing one-way tags permit both directions only for this audit.
"""
import collections
import heapq
import json
import math
from pathlib import Path

data=json.loads(Path('docs/concepts/busan-major-road-geography.json').read_text(encoding='utf-8'))
roads=[f for f in data['features'] if f['tags'].get('highway')]
graph=collections.defaultdict(list);undirected=collections.defaultdict(set);positions={};named=collections.defaultdict(set)
assumed=[]
for f in roads:
    ids=f.get('nodeIds');coords=f['coordinates']
    if not ids or len(ids)!=len(coords):raise ValueError(f"Missing source node IDs for {f['id']}")
    tags=f['tags'];oneway=tags.get('oneway')
    if oneway not in ['yes','1','true','-1','no','0','false']:assumed.append(f['id'])
    for node,coord in zip(ids,coords):
        if node in positions and positions[node]!=coord:raise ValueError(f'Node coordinate conflict {node}')
        positions[node]=coord;named[tags.get('name','')].add(node)
    for a,b in zip(ids,ids[1:]):
        ax,ay=positions[a];bx,by=positions[b]
        length=6371000*math.hypot(math.radians(bx-ax)*math.cos(math.radians((ay+by)/2)),math.radians(by-ay))
        if a==b:continue
        undirected[a].add(b);undirected[b].add(a)
        if oneway!='-1':graph[a].append((b,length,f['id']))
        if oneway not in ['yes','1','true']:graph[b].append((a,length,f['id']))

component={};sizes=[]
for start in positions:
    if start in component:continue
    index=len(sizes);stack=[start];component[start]=index;count=0
    while stack:
        a=stack.pop();count+=1
        for b in undirected[a]:
            if b not in component:component[b]=index;stack.append(b)
    sizes.append(count)

def anchor(name,southernmost=False):
    nodes=named[name]
    if not nodes:raise ValueError('Missing named anchor '+name)
    if southernmost:return min(nodes,key=lambda n:positions[n][1])
    cx=sum(positions[n][0] for n in nodes)/len(nodes);cy=sum(positions[n][1] for n in nodes)/len(nodes)
    return min(nodes,key=lambda n:(positions[n][0]-cx)**2+(positions[n][1]-cy)**2)

def path(start,end,allowed_highways=None):
    queue=[(0,start)];dist={start:0};previous={}
    while queue:
        length,a=heapq.heappop(queue)
        if length!=dist[a]:continue
        if a==end:
            way_ids=[];edges=[];node=a
            while node!=start:
                prev,way=previous[node]
                edges.append({'fromNode':prev,'toNode':node,'wayId':way})
                if not way_ids or way_ids[-1]!=way:way_ids.append(way)
                node=prev
            return {'candidateFound':True,'lengthMetres':round(length,1),'wayIds':list(reversed(way_ids)),'traversedEdges':list(reversed(edges))}
        for b,weight,way in graph[a]:
            if allowed_highways is not None and road_by_id[way]['tags'].get('highway') not in allowed_highways:
                continue
            cost=length+weight
            if cost<dist.get(b,float('inf')):dist[b]=cost;previous[b]=(a,way);heapq.heappush(queue,(cost,b))
    return {'candidateFound':False,'reason':'No path in selected extracted graph; not proof that the real road is disconnected.'}

road_by_id={f['id']:f for f in roads}
start=anchor('해운대해변로');end=anchor('다대로',True)
def via_way(start,end,way_id):
    f=next(f for f in roads if f['id']==way_id)
    if f['tags'].get('oneway')!='yes' or len(f['nodeIds'])!=2:
        raise ValueError('Expected inspected one-way bridge span')
    a,b=f['nodeIds'];before=path(start,a);after=path(b,end)
    if not before['candidateFound'] or not after['candidateFound']:
        return {'candidateFound':False,'requiredWay':way_id,'before':before,'after':after}
    span=next(weight for dest,weight,way in graph[a] if dest==b and way==way_id)
    return {'candidateFound':True,'requiredWay':way_id,'requiredNodeSequence':[a,b],
            'lengthMetres':round(before['lengthMetres']+span+after['lengthMetres'],1),
            'wayIds':before['wayIds']+[way_id]+after['wayIds']}
report={'status':'candidate_topology_only_not_legal_route_validation','wayCount':len(roads),'nodeCount':len(positions),
        'sharedNodePolicy':'Only identical OSM node IDs connect. Geometric crossings do not.',
        'componentCount':len(sizes),'largestComponentSizes':sorted(sizes,reverse=True)[:12],
        'missingOnewayAssumedBidirectionalWayIds':assumed,
        'anchors':{'haeundae':{'node':start,'coordinate':positions[start],'selection':'Nearest source node to mean of named Haeundae beach road nodes'},
                   'dadaepo':{'node':end,'coordinate':positions[end],'selection':'Southernmost source node on named Dadae-ro'}},
        'haeundaeToDadaepo':path(start,end),'dadaepoToHaeundae':path(end,start),
        'viaGwanganBridgeOutbound':via_way(start,end,580959059),
        'viaGwanganBridgeReturn':via_way(end,start,580959066),
        'limitations':['Turn-restriction relations not imported','No lane-level access verification','Source coverage and road-class gaps remain','OSM tags not current official traffic rules']}
# Review the western connection separately: shortest distance can choose a
# surface exit instead of the elevated through road. Preserve both candidates.
through_start=road_by_id[77488333]['nodeIds'][-1]
through_end=road_by_id[506566972]['nodeIds'][0]
allowed={'trunk','trunk_link','motorway','motorway_link'}
through=path(through_start,through_end,allowed)
through['startNode']=through_start
through['endNode']=through_end
through['selectionPolicy']='Only trunk/motorway classes and links; not proof of signal-free or legal travel'
through['originalShortestCandidate']=path(through_start,through_end)
report['gwanganWestThroughCandidate']=through
if through['candidateFound']:
    span=road_by_id[580959059]
    first=path(start,span['nodeIds'][0])
    bridge=path(span['nodeIds'][0],span['nodeIds'][-1],allowed)
    west=path(span['nodeIds'][-1],through_start,allowed)
    last=path(through_end,end)
    parts=[first,bridge,west,through,last]
    if all(p['candidateFound'] for p in parts):
        ids=[]
        for part in parts:
            for way in part['wayIds']:
                if not ids or ids[-1]!=way:ids.append(way)
        report['viaGwanganBridgeOutboundThroughCandidate']={
            'candidateFound':True,'wayIds':ids,
            'lengthMetres':round(sum(p['lengthMetres'] for p in parts),1),
            'requiredWay':580959059,
            'selectionPolicy':'Gwangan west connection constrained by road class; other route sections retain original candidate policy',
            'legalRouteVerified':False,'laneConnectionsVerified':False}
# Reverse coastal through candidate explicitly includes Harbor Bridge,
# Sinseondae underpass and the eastbound Gwangan span in that order.
required_return=[726084113,506566974,580959066]
parts=[];cursor=end
for index,way_id in enumerate(required_return):
    f=road_by_id[way_id]
    if f['tags'].get('oneway')!='yes':raise ValueError('Required way direction must be explicit')
    parts.append(path(cursor,f['nodeIds'][0],None if index==0 else allowed))
    # Path on a single way is reconstructed explicitly to avoid choosing a shortcut.
    span_length=0
    for a,b in zip(f['nodeIds'],f['nodeIds'][1:]):
        span_length+=next(w for target,w,way in graph[a] if target==b and way==way_id)
    parts.append({'candidateFound':True,'wayIds':[way_id],'lengthMetres':span_length})
    cursor=f['nodeIds'][-1]
parts.append(path(cursor,start))
if all(p['candidateFound'] for p in parts):
    ids=[]
    for part in parts:
        for way in part['wayIds']:
            if not ids or ids[-1]!=way:ids.append(way)
    report['viaGwanganBridgeReturnThroughCandidate']={
        'candidateFound':True,'wayIds':ids,'lengthMetres':round(sum(p['lengthMetres'] for p in parts),1),
        'requiredWaysInOrder':required_return,
        'selectionPolicy':'Harbor bridge, Sinseondae tunnel and Gwangan span forced; intervening connectors restricted to trunk/motorway classes',
        'legalRouteVerified':False,'laneConnectionsVerified':False}
else:
    report['viaGwanganBridgeReturnThroughCandidate']={'candidateFound':False,'requiredWaysInOrder':required_return,'parts':parts}
Path('docs/busan-road-connectivity-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:report[k] for k in ['wayCount','nodeCount','componentCount','largestComponentSizes']}))
print(json.dumps({'outboundFound':report['haeundaeToDadaepo']['candidateFound'],'returnFound':report['dadaepoToHaeundae']['candidateFound']}))
