"""Plot source-way geometry for through-route review, not navigation."""
import json
import math
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

root=Path(__file__).resolve().parents[1]
data=json.loads((root/'docs/concepts/busan-major-road-geography.json').read_text(encoding='utf-8'))
audit=json.loads((root/'docs/busan-road-connectivity-audit.json').read_text(encoding='utf-8'))
features={f['id']:f for f in data['features']}
plt.rcParams.update({'font.family':'Malgun Gothic','axes.unicode_minus':False,'font.size':10})
def xy(p):
    return ((p[0]-129.06)*111.195*math.cos(math.radians(35.12)),(p[1]-35.12)*111.195)
def lines(ids):
    return [[xy(p) for p in features[i]['coordinates']] for i in ids]
def draw(ax,ids,color,width=1,style='solid',label=None,zorder=2):
    ax.add_collection(LineCollection(lines(ids),colors=color,linewidths=width,linestyles=style,label=label,zorder=zorder))
roads=[f['id'] for f in data['features'] if f['tags'].get('highway')]
coast=[f['id'] for f in data['features'] if f['tags'].get('natural')=='coastline']
out=audit['viaGwanganBridgeOutboundThroughCandidate']['wayIds']
back=audit['viaGwanganBridgeReturnThroughCandidate']['wayIds']
fig,(ax,detail)=plt.subplots(1,2,figsize=(17,9),gridspec_kw={'width_ratios':[1.5,1]},facecolor='#f5f7fa')
for target in [ax,detail]:
    target.set_facecolor('#f5f7fa');draw(target,roads,'#d7dce3',.55);draw(target,coast,'#8cb3c4',.9)
    target.set_aspect('equal');target.set_xlabel('동서 거리 (km, 기준점 129.06°E)');target.set_ylabel('남북 거리 (km, 기준점 35.12°N)')
    target.grid(alpha=.12)
draw(ax,out,'#dc6928',2.4,label='해운대 → 다대포 후보')
draw(ax,back,'#1c77b8',1.7,'dashed',label='다대포 → 해운대 후보',zorder=3)
ax.autoscale();ax.set_xlim(-12,12);ax.set_ylim(-10,9)
for name,p,offset in [('해운대',[129.16,35.16],(5,8)),('광안대교',[129.128,35.146],(18,7)),('부산항대교',[129.072,35.104],(10,-18)),('영도',[129.055,35.085],(12,-16)),('남항대교',[129.03,35.083],(-70,-15)),('다대포',[128.97,35.05],(7,-20)),('서면·황령산은 별도 조사 범위',[129.065,35.165],(-90,18))]:
    ax.annotate(name,xy(p),xytext=offset,textcoords='offset points',fontsize=10,bbox={'facecolor':'white','alpha':.8,'edgecolor':'none','pad':2})
ax.legend(loc='lower right');ax.set_title('전체 해안 골격 · 양방향 후보',fontsize=15,pad=14)
old=set(audit['viaGwanganBridgeOutbound']['wayIds'])|set(audit['viaGwanganBridgeReturn']['wayIds'])
new=set(out)|set(back)
draw(detail,sorted(old-new),'#a34680',3,'dotted',label='기존 후보만 포함한 선형')
draw(detail,out,'#dc6928',2.5,label='서향 통과 후보')
draw(detail,back,'#1c77b8',2,'dashed',label='동향 통과 후보')
lo=xy([129.09,35.11]);hi=xy([129.125,35.141]);detail.set_xlim(lo[0],hi[0]);detail.set_ylim(lo[1],hi[1])
for name,way in [('대연고가도로',77488347),('신선대지하차도 북측\n태그 경계 후보',506566972),('광안대교 서측',382760546)]:
    f=features[way];p=f['coordinates'][0] if way==506566972 else f['coordinates'][len(f['coordinates'])//2]
    detail.annotate(name,xy(p),xytext=(-90,-30),textcoords='offset points',fontsize=9,arrowprops={'arrowstyle':'-','color':'#56616e'},bbox={'facecolor':'white','alpha':.9,'edgecolor':'none'})
detail.legend(loc='lower right');detail.set_title('서측 접속부 · 지상 경유 후보 비교',fontsize=15,pad=14)
fig.suptitle('부산 주요 도로 연결 검토도',fontsize=23,y=.97)
fig.text(.5,.915,'실제 평면 좌표 기반 / 높이·차선 연결·통행 가능 여부 미검증 / 게임 축척 확정 전',ha='center',fontsize=12,color='#57616d')
fig.text(.05,.04,'© OpenStreetMap contributors · ODbL 1.0 | 원본 선형 전체를 표시하므로 출발·도착 부근의 일부 선은 경로보다 길게 보일 수 있음',fontsize=10)
fig.text(.05,.015,'선의 교차는 접속을 뜻하지 않음. 지하 구간도 평면에 표시함. 최신 경로 후보는 busan-road-connectivity-audit.json 기준.',fontsize=10)
fig.subplots_adjust(top=.86,bottom=.12,wspace=.2)
dest=root/'docs/concepts/busan-coastal-through-candidates.png';fig.savefig(dest,dpi=160);plt.close(fig)
print(dest)
