"""Whole arterial skeleton with reviewed source-graph branch candidates."""
import json, math
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from busan_reference_sources import load_reference
root=Path(__file__).resolve().parents[1]
data=load_reference();features={f['id']:f for f in data['features']}
audit=json.loads((root/'docs/busan-road-connectivity-audit.json').read_text(encoding='utf-8'))
branch=json.loads((root/'docs/busan-city-branch-candidates.json').read_text(encoding='utf-8'))
routes={r['id']:r for r in branch['routes']}
plt.rcParams.update({'font.family':'Malgun Gothic','axes.unicode_minus':False,'font.size':10})
def xy(p):return ((p[0]-129.06)*111.195*math.cos(math.radians(35.12)),(p[1]-35.12)*111.195)
def draw(ax,ids,color,width=1,style='solid',label=None):
    assert all(i in features for i in ids)
    ax.add_collection(LineCollection([[xy(p) for p in features[i]['coordinates']] for i in ids],colors=color,linewidths=width,linestyles=style,label=label))
positions={n:p for f in features.values() for n,p in zip(f.get('nodeIds',[]),f['coordinates'])}
def draw_routes(ax,keys,color,width,style='solid',label=None):
    segments=[];seen=set()
    for key in keys:
        route=routes[key];edges=route['traversedEdges']
        assert edges[0]['fromNode']==branch['anchors'][route['from']]['node']
        assert edges[-1]['toNode']==branch['anchors'][route['to']]['node']
        for e in edges:
            ident=(e['fromNode'],e['toNode'],e['wayId'])
            if ident in seen:continue
            seen.add(ident)
            segments.append([xy(positions[e['fromNode']]),xy(positions[e['toNode']])])
    ax.add_collection(LineCollection(segments,colors=color,linewidths=width,linestyles=style,label=label))
fig,(ax,detail)=plt.subplots(1,2,figsize=(17,10),gridspec_kw={'width_ratios':[1.6,1]},facecolor='#f5f7fa')
for a in [ax,detail]:
 a.set_facecolor('#f5f7fa');a.set_aspect('equal');a.grid(alpha=.12)
 draw(a,[i for i,f in features.items() if f['tags'].get('highway')],'#d9dee4',.5)
 draw(a,[i for i,f in features.items() if f['tags'].get('natural')=='coastline'],'#8bb8c8',.8)
 draw(a,audit['viaGwanganBridgeOutboundThroughCandidate']['wayIds'],'#da6b2a',2.4,label='해운대 → 다대포')
 draw(a,audit['viaGwanganBridgeReturnThroughCandidate']['wayIds'],'#247bb1',1.6,'dashed',label='다대포 → 해운대')
 draw_routes(a,['coastToCity','cityToGwanganMainline'],'#8c4aa7',2,label='서면 진입·복귀 후보')
 draw_routes(a,['cityToParkingAreaJunction','parkingAreaJunctionToCity','parkingAreaJunctionToGwanganMainline'],'#218b68',1.6,'dashdot',label='황령산 접근·복귀 후보')
 draw_routes(a,['cityToStationFront','stationNorthboundToCity','stationFrontToChungmuCoast','chungmuCoastToStationNorthbound'],'#ad4d52',1.8,label='서면–부산역–충무동 후보')
 a.set_xlabel('동서 거리 (km)');a.set_ylabel('남북 거리 (km)')
ax.set_xlim(-12,12);ax.set_ylim(-10,9);detail.set_xlim(-3,7);detail.set_ylim(0,7)
for name,p,offset in [('해운대',[129.16,35.16],(10,10)),('광안대교',[129.128,35.146],(10,-10)),('부산역 앞',[129.04,35.115],(-80,10)),('부산항대교',[129.072,35.104],(10,-15)),('영도',[129.055,35.085],(10,-14)),('송도·남항대교',[129.03,35.083],(-90,0)),('다대포',[128.97,35.05],(10,-15))]:
 ax.annotate(name,xy(p),xytext=offset,textcoords='offset points',bbox=dict(facecolor='white',alpha=.9,edgecolor='none',pad=2))
for key,label,offset in [('seomyeonReference','서면 기준점',(-90,15)),('parkingAreaRoadJunction','황령산 주차장 부근 도로',(8,20)),('gwanganCityExitEnd','도심 이탈부',(5,-30)),('gwanganHaeundaeBoundMainline','해운대행 본선',(5,10))]:
 p=xy(branch['anchors'][key]['lonLat']);detail.scatter(*p,s=25,c='#222b3a',zorder=5)
 detail.annotate(label,p,xytext=offset,textcoords='offset points',fontsize=9,arrowprops=dict(arrowstyle='-',color='#687080'),bbox=dict(facecolor='white',alpha=.9,edgecolor='none',pad=2))
ax.set_title('전체 해안 간선과 도심·산길',fontsize=15);detail.set_title('서면·황령산 연결 확대',fontsize=15)
ax.legend(loc='lower right',fontsize=9)
fig.suptitle('부산 큰길 골격 · 해안 간선 + 도심·산길 가지',fontsize=22,y=.97)
fig.text(.5,.92,'지도상의 방향별 경로 후보 / 실제 차선·회전 제한·높이 미검증 / 거리 압축 전',ha='center',color='#56616d',fontsize=12)
fig.text(.05,.045,'도심·산길은 실제 통과 노드 사이만 표시. 해안은 원본 도로 전체 표시. 선이 겹쳐도 교차로라는 뜻은 아님.',fontsize=10)
fig.text(.05,.02,'© OpenStreetMap contributors · ODbL 1.0 | 회색: 참고 도로 · 청회색: 해안선 | 황령산 목적지는 정상·확정 주차장 입구가 아님.',fontsize=10)
fig.subplots_adjust(top=.86,bottom=.12,wspace=.18)
p=root/'docs/concepts/busan-road-skeleton-with-branches.png';fig.savefig(p,dpi=160);plt.close(fig);print(p)
