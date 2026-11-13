"""Check the explicitly sourced station and Jagalchi-area via-node prohibitions."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def read(p):return json.loads((root/p).read_text(encoding='utf-8'))
relations=read('docs/busan-central-brt-reference.json')['stationSourceAudit']['turnRestrictionRelations']
for relation in read('docs/busan-jagalchi-corridor.json')['endpointRestrictionAudit']['uniqueRestrictionRelations']:
 relations.append({**relation,'relationId':relation['id']})
routes=read('docs/busan-city-branch-candidates.json')['routes']
checks=[]
for route in routes:
 edges=route.get('traversedEdges',[])
 assert edges and all(a['toNode']==b['fromNode'] for a,b in zip(edges,edges[1:]))
 for relation in relations:
  members={m['role']:m for m in relation['members']}
  assert members['via']['type']=='node'
  rule=relation['tags']['restriction'];assert rule in ['no_left_turn','no_right_turn','no_u_turn']
  via=members['via']['ref'];fw=int(members['from']['ref']);tw=int(members['to']['ref'])
  traversals=[(a,b) for a,b in zip(edges,edges[1:]) if a['toNode']==via]
  violations=[]
  for a,b in traversals:
   if a['wayId']==fw and b['wayId']==tw:
    if rule=='no_u_turn' and fw==tw and a['fromNode']!=b['toNode']:continue
    violations.append({'incoming':a,'outgoing':b})
  checks.append({'route':route['id'],'relationId':relation['relationId'],'viaNodeVisited':bool(traversals),'violations':violations})
report={'status':'limited_source_relation_check_not_legal_validation','relationCount':len(relations),'routeCount':len(routes),'checks':checks,'violationCount':sum(len(c['violations']) for c in checks),'limitations':['Only cached station-area and Jagalchi incident-way relations; no claim of complete turn coverage','Does not modify routing or validate present traffic rules','Conditional, lane-specific and via-way restrictions are outside this input set']}
(root/'docs/busan-known-turn-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print({k:v for k,v in report.items() if k not in ['checks','limitations']});print('via-node visits',sum(c['viaNodeVisited'] for c in checks))
