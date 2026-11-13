"""Check city/mountain branch candidates using the same source-node graph.

Endpoints are explicitly selected reference nodes, not confirmed destinations.
"""
import json
import math
import runpy
from pathlib import Path

root=Path(__file__).resolve().parents[1]
g=runpy.run_path(str(root/'tools/audit-busan-road-connectivity.py'))
roads=g['roads'];positions=g['positions'];path=g['path'];by=g['road_by_id']
supplement=json.loads((root/'docs/concepts/busan-mountain-connectors.json').read_text(encoding='utf-8'))
for f in supplement['features']:
    if f['id'] in by:raise ValueError('Supplement unexpectedly duplicates a base way')
    by[f['id']]=f;roads.append(f)
    for node,p in zip(f['nodeIds'],f['coordinates']):
        if node in positions and positions[node]!=p:raise ValueError('Source node coordinate changed')
        positions[node]=p
    for a,b in zip(f['nodeIds'],f['nodeIds'][1:]):
        ac,bc=positions[a],positions[b]
        w=6371000*math.hypot(math.radians(bc[0]-ac[0])*math.cos(math.radians((bc[1]+ac[1])/2)),math.radians(bc[1]-ac[1]))
        if f['tags'].get('oneway')!='-1':g['graph'][a].append((b,w,f['id']))
        if f['tags'].get('oneway') not in ['yes','1','true']:g['graph'][b].append((a,w,f['id']))

def named_nodes(name,classes=None):
    return {n for f in roads if f['tags'].get('name')==name
            and (classes is None or f['tags'].get('highway') in classes)
            for n in f['nodeIds']}

central=named_nodes('중앙대로')
gaya=named_nodes('가야대로')
seomyeon=sorted(central&gaya)
if not seomyeon:
    raise ValueError('No shared source node for Jungang-daero/Gaya-daero')
# Preserve multiple carriageway nodes, choose northernmost solely for this probe.
city=max(seomyeon,key=lambda n:positions[n][1])
mountain=named_nodes('황령산로',{'tertiary'})
if not mountain:raise ValueError('No tertiary Hwangnyeongsan-ro nodes')
cx=sum(positions[n][0] for n in mountain)/len(mountain)
cy=sum(positions[n][1] for n in mountain)/len(mountain)
hill=min(mountain,key=lambda n:(positions[n][0]-cx)**2+(positions[n][1]-cy)**2)
exit_way=by[382760174]
coast=exit_way['nodeIds'][-1]
anchors={
 'gwanganCityExitEnd':{'node':coast,'lonLat':positions[coast], 'selection':'End of destination-tagged Seomyeon/Gwangalli ramp 382760174'},
 'seomyeonReference':{'node':city,'lonLat':positions[city], 'selection':'Northernmost shared node of named Jungang-daero and Gaya-daero', 'otherCarriagewayCandidates':seomyeon},
 'hwangnyeongsanRoadReference':{'node':hill,'lonLat':positions[hill], 'selection':'Tertiary Hwangnyeongsan-ro source node nearest mean of its vertices; NOT summit or parking entrance'}}
parking_approach='4655159649'
anchors['parkingAreaRoadJunction']={'node':parking_approach,'lonLat':positions[parking_approach],
    'selection':'Shared node of service road 471358748 and parking-area side road 471358749; NOT verified parking gate'}
gwangan_return=by[580959066]['nodeIds'][0]
anchors['gwanganHaeundaeBoundMainline']={'node':gwangan_return,'lonLat':positions[gwangan_return], 'selection':'Start of directed main-span way 580959066 toward Haeundae; NOT the city exit ramp used in the opposite direction'}
# Station stop is only a location reference; select a node on the named road,
# never snap the bus platform into the drivable graph.
brt=json.loads((root/'docs/busan-central-brt-reference.json').read_text(encoding='utf-8'))
station_stop=next(x for x in brt['stationSourceAudit']['busStops'] if x['nodeId']=='5004274563')
slon,slat=station_stop['lonLat']
station=min(central,key=lambda n:(positions[n][0]-slon)**2*math.cos(math.radians(slat))**2+(positions[n][1]-slat)**2)
anchors['stationFrontRoadReference']={'node':station,'lonLat':positions[station], 'selection':'Named Jungang-daero node nearest source bus-stop location 5004274563; not a station gate or stop access connection'}
north_way=by[1355585538]
north_station=north_way['nodeIds'][0]
anchors['stationNorthboundRoadReference']={'node':north_station,'lonLat':positions[north_station], 'selection':'Source start of northbound one-way Jungang-daero 1355585538; opposite carriageway reference, no cross-median connection implied'}
west_city=by[511894556]['nodeIds'][-1]
anchors['chungmuCoastalReference']={'node':west_city,'lonLat':positions[west_city], 'selection':'End of Chungmu-daero way 511894556 on the westbound coastal candidate; not all junction turns'}
queries=[('stationFrontToChungmuCoast','stationFrontRoadReference','chungmuCoastalReference'),
         ('chungmuCoastToStationNorthbound','chungmuCoastalReference','stationNorthboundRoadReference'),
         ('stationNorthboundToCity','stationNorthboundRoadReference','seomyeonReference'),
         ('cityToStationFront','seomyeonReference','stationFrontRoadReference'),
         ('stationFrontToCity','stationFrontRoadReference','seomyeonReference'),
         ('cityToGwanganMainline','seomyeonReference','gwanganHaeundaeBoundMainline'),
         ('parkingAreaJunctionToGwanganMainline','parkingAreaRoadJunction','gwanganHaeundaeBoundMainline'),
         ('coastToCity','gwanganCityExitEnd','seomyeonReference'),
         ('cityToMountainRoad','seomyeonReference','hwangnyeongsanRoadReference'),
         ('mountainRoadToCity','hwangnyeongsanRoadReference','seomyeonReference'),
         ('cityToParkingAreaJunction','seomyeonReference','parkingAreaRoadJunction'),
         ('parkingAreaJunctionToCity','parkingAreaRoadJunction','seomyeonReference')]
results=[]
for key,a,b in queries:
    result=path(anchors[a]['node'],anchors[b]['node'])
    result.update({'id':key,'from':a,'to':b,'laneConnectionsVerified':False})
    if result['candidateFound']:
        names=[]
        for i in result['wayIds']:
            name=by[i]['tags'].get('name','이름 없는 연결로')
            if not names or names[-1]!=name:names.append(name)
        result['roadNameSequence']=names
        result['sourceWays']=[{'wayId':i,'tags':by[i]['tags']} for i in result['wayIds']]
        for a_id,b_id in zip(result['wayIds'],result['wayIds'][1:]):
            assert set(by[a_id]['nodeIds'])&set(by[b_id]['nodeIds'])
        assert all(by[i]['tags']['highway'] not in {'footway','path','steps','pedestrian','track'} for i in result['wayIds'])
    results.append(result)
report={'status':'candidate_topology_only','anchors':anchors,'routes':results,
        'supplementalGeometry':'concepts/busan-mountain-connectors.json',
        'unityBuildEvidence':'busan-modeling-research.md section 069; rebuild required if geometry changes',
        'limitations':['Not current legal routing; restrictions and lane connectors unverified',
                       'Mountain reference is not summit or confirmed visitor parking',
                       'Selected road extract omits many local streets',
                       'Seomyeon endpoint is one carriageway node, not all junction movements',
                       'Return candidates terminate at the Haeundae-bound span start; entrance permissions and every lane movement remain unverified']}
(root/'docs/busan-city-branch-candidates.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps([{k:r[k] for k in ['id','candidateFound']} | {'roadNames':r.get('roadNameSequence')} for r in results],ensure_ascii=False))
