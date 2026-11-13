"""Compare assumed tunnel centreline with terrain; difference is not cover thickness."""
import gzip,json,math
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
CACHE=Path('C:/c/Github/PleosDemo-local-backups/busan-research/terrain')
tiles={i:np.frombuffer(gzip.decompress((CACHE/f'N35E{i}.hgt.gz').read_bytes()),dtype='>i2').reshape(3601,3601) for i in (128,129)}
def terrain(p):
    lon=129.06+math.degrees(p['x']/(6371000*math.cos(math.radians(35.12))))
    lat=35.12+math.degrees(p['z']/6371000)
    base=math.floor(lon);r=(36-lat)*3600;c=(lon-base)*3600
    ri=int(r);ci=int(c);fr=r-ri;fc=c-ci
    a=tiles[base][ri:ri+2,ci:ci+2].astype(float)
    assert a.shape==(2,2) and not np.any(a==-32768)
    return a[0,0]*(1-fr)*(1-fc)+a[1,0]*fr*(1-fc)+a[0,1]*(1-fr)*fc+a[1,1]*fr*fc
data=json.loads((ROOT/'unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanCheonmaTunnelDraft.json').read_text())
by={int(g['id']):g for g in data['guides']}
plt.rcParams['font.family']='Malgun Gothic';plt.rcParams['axes.unicode_minus']=False
fig,axes=plt.subplots(2,1,figsize=(12,8),layout='constrained');reports=[]
for ax,chain,label in zip(axes,[[795662495,666175300],[666175301,680031471]],['서쪽 → 남항대교','남항대교 → 서쪽']):
    pts=by[chain[0]]['points']+by[chain[1]]['points'][1:]
    distance=[0]
    for a,b in zip(pts,pts[1:]):distance.append(distance[-1]+math.hypot(a['x']-b['x'],a['z']-b['z']))
    ground=np.array([terrain(p) for p in pts]);road=np.array([p['y'] for p in pts]);diff=ground-road
    ax.plot(distance,ground,color='#658253',label='지형 표고 자료')
    ax.plot(distance,road,color='#bb4d28',label='임시 도로 중심선 높이')
    flagged=np.where(diff<5)[0]
    ax.scatter(np.array(distance)[flagged],road[flagged],color='#98307d',s=12,label='지형과 높이 차 5m 미만: 재검토')
    ax.set(title=label,xlabel='임시 선형을 따른 거리(m)',ylabel='자료상 높이(m)');ax.grid(alpha=.2);ax.legend(fontsize=8)
    reports.append({'chain':chain,'sampleCount':len(pts),'minimumTerrainMinusDraftM':float(diff.min()),'samplesBelowTerrainByLessThan5M':len(flagged),
                    'reviewSamples':[{'distanceM':distance[i],'terrainY':float(ground[i]),'draftY':float(road[i]),'point':pts[i]} for i in flagged]})
fig.suptitle('천마–감천 지하구간 임시 종단 비교\n실측 선형 아님 · 지형과 중심선 높이 차는 터널 천장 위 흙 두께가 아님',fontsize=14)
out=ROOT/'docs/concepts/busan-cheonma-draft-profile.png';fig.savefig(out,dpi=150);plt.close(fig)
(ROOT/'docs/busan-cheonma-terrain-audit.json').write_text(json.dumps({'researchSection':108,'profiles':reports,'limitations':['5m is an arbitrary review threshold, not a structural standard.','Terrain may contain structure/vegetation effects.','Tunnel ceiling, open cuts, portal geometry and actual alignment not modeled.']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print([{k:v for k,v in r.items() if k!='reviewSamples'} for r in reports])
