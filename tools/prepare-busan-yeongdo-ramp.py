"""Preserve a source-node-connected Yeongdo inbound ramp candidate and map it."""
import json
import math
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.font_manager import FontProperties

data=json.loads(Path('docs/concepts/busan-major-road-geography.json').read_text(encoding='utf-8'))
lookup={f['id']:f for f in data['features']}
sequence=[374786802,1123296785,800579304,705053184,705053185]
main_id=726084113;through_id=374785779
def metres(coords):
    return sum(6371000*math.hypot(math.radians(b[0]-a[0])*math.cos(math.radians((a[1]+b[1])/2)),math.radians(b[1]-a[1])) for a,b in zip(coords,coords[1:]))
segments=[];previous=None
for ident in sequence+[main_id]:
    f=lookup[ident];nodes=f['nodeIds']
    assert f['tags'].get('oneway')=='yes'
    assert previous is None or previous==nodes[0]
    previous=nodes[-1]
    segments.append({'wayId':ident,'sourceUrl':f'https://www.openstreetmap.org/way/{ident}',
                     'fromNode':nodes[0],'toNode':nodes[-1],'coordinates':f['coordinates'],
                     'lengthMetres':round(metres(f['coordinates']),2),'tags':f['tags']})
merge=lookup[sequence[-1]]['nodeIds'][-1]
assert merge==lookup[main_id]['nodeIds'][0]==lookup[through_id]['nodeIds'][-1]
entry=lookup[sequence[0]]['nodeIds'][0]
report={'status':'OSM_shared_node_candidate_not_verified_lane_merge',
        'entry':{'nodeId':entry,'coordinate':lookup[sequence[0]]['coordinates'][0],'road':'해양로'},
        'merge':{'nodeId':merge,'coordinate':lookup[main_id]['coordinates'][0],'throughWayId':through_id,'outgoingWayId':main_id},
        'rampWayIds':sequence,'rampPlanLengthMetres':round(sum(metres(lookup[i]['coordinates']) for i in sequence),2),
        'segments':segments,
        'limitations':['Planar OSM geometry; not surveyed ramp length or height',
                      'Ground-entry traffic signals and permitted turns unverified',
                      'Shared-node merge does not locate bollard termination or lane-change permission',
                      'OSM lanes=2 on ramp conflicts with earlier single-lane visual impression; retain both for review',
                      'No bridge-deck elevation inferred from layer tags']}
Path('docs/busan-yeongdo-ramp-candidate.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
fig,ax=plt.subplots(figsize=(12,11),facecolor='#132b37');ax.set_facecolor('#132b37')
for f in data['features']:
    pts=f['coordinates']
    if not any(129.055<x<129.064 and 35.0978<y<35.1045 for x,y in pts):continue
    coast=f['tags'].get('natural')=='coastline'
    ax.add_collection(LineCollection([pts],colors='#376875' if coast else '#53616b',linewidths=1.2 if coast else .8))
colors=['#4edbbd','#4edbbd','#4edbbd','#4edbbd','#4edbbd','#ffcf65']
for index,(segment,color) in enumerate(zip(segments,colors)):
    pts=segment['coordinates'];ax.plot([p[0] for p in pts],[p[1] for p in pts],color=color,lw=3)
    mid=max(1,len(pts)//2)
    ax.annotate('',xy=pts[mid],xytext=pts[mid-1],arrowprops={'arrowstyle':'->','color':'white','lw':1.8,'mutation_scale':16})
font=FontProperties(fname='C:/Windows/Fonts/malgun.ttf',size=11)
for label,point,offset in [('해양로 진입 후보',report['entry']['coordinate'],(-5,-45)),('본선 공유 지점',report['merge']['coordinate'],(-160,30))]:
    ax.scatter(*point,color='#ffcf65',s=50,zorder=10)
    ax.annotate(label,point,xytext=offset,textcoords='offset points',fontproperties=font,color='white',arrowprops={'arrowstyle':'-','color':'white'},bbox={'facecolor':'#132b37','edgecolor':'none','alpha':.9})
ax.set_xlim(129.055,129.064);ax.set_ylim(35.0978,35.1045);ax.set_aspect(1/math.cos(math.radians(35.1)))
ax.tick_params(colors='#a8bdc9');ax.ticklabel_format(style='plain',useOffset=False);ax.grid(alpha=.12)
ax.set_title('YEONGDO | Inbound ramp shared-node chain\nGreen: ramp / Yellow: Gamman-bound main road / Gray: other roads',color='white',pad=18)
fig.text(.12,.055,'Candidate topology only. Heights, lane changes and turn restrictions unverified.',color='#d8e3eb',fontsize=10)
fig.text(.12,.03,'© OpenStreetMap contributors | ODbL 1.0 | openstreetmap.org/copyright',color='#9cb5c4',fontsize=10)
fig.savefig('docs/concepts/busan-yeongdo-ramp-candidate.png',dpi=150,facecolor=fig.get_facecolor());plt.close(fig)
print(json.dumps({'rampSegments':len(sequence),'entryNode':entry,'mergeNode':merge,'rampPlanLengthMetres':report['rampPlanLengthMetres'],'sharedNodeChecks':'passed'}))
