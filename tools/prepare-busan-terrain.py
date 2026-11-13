"""Sample Mapzen Skadi HGT for regional terrain context, not road engineering."""
import argparse
from datetime import datetime, timezone
import gzip
import json
import math
from pathlib import Path
import numpy as np
from busan_reference_sources import load_reference

parser=argparse.ArgumentParser();parser.add_argument('cache',type=Path);args=parser.parse_args()
tiles={}
for lon in [128,129]:
    raw=gzip.decompress((args.cache/f'N35E{lon}.hgt.gz').read_bytes())
    a=np.frombuffer(raw,dtype='>i2');n=int(math.sqrt(a.size))
    assert n==3601 and n*n==a.size
    tiles[lon]=a.reshape(n,n)

def sample(lon,lat):
    base=int(math.floor(lon));a=tiles[base]
    r=(36-lat)*3600;c=(lon-base)*3600
    ri=min(3599,max(0,int(r)));ci=min(3599,max(0,int(c)))
    block=a[ri:ri+2,ci:ci+2].astype(float)
    if np.any(block==-32768):raise ValueError(f'DEM void at {lon},{lat}')
    fr=r-ri;fc=c-ci
    return float(block[0,0]*(1-fr)*(1-fc)+block[0,1]*(1-fr)*fc+block[1,0]*fr*(1-fc)+block[1,1]*fr*fc)

radius=6371000;origin_lon=129.06;origin_lat=35.12
def project(lon,lat,height):
    return {'x':round(radius*math.radians(lon-origin_lon)*math.cos(math.radians(origin_lat)),3),
            'y':round(height,3),'z':round(radius*math.radians(lat-origin_lat),3)}
west,south,east,north=128.925,35.03,129.2,35.195
columns,rows=321,241
vertices=[]
for lat in np.linspace(south,north,rows):
    for lon in np.linspace(west,east,columns):vertices.append(project(lon,lat,sample(lon,lat)))
geo=load_reference()
guides=[];omitted=[]
for f in geo['features']:
    t=f['tags']
    if t.get('bridge') not in (None,'no') or t.get('tunnel') not in (None,'no'):
        omitted.append(f['id']);continue
    # Resample long segments before draping, so sparse road nodes cannot span a ridge.
    coordinates=f['coordinates'];points=[]
    for a,b in zip(coordinates,coordinates[1:]):
        pa=project(*a,0);pb=project(*b,0);length=math.hypot(pb['x']-pa['x'],pb['z']-pa['z'])
        count=max(1,math.ceil(length/35))
        for i in range(count):
            t=i/count;lon=a[0]+(b[0]-a[0])*t;lat=a[1]+(b[1]-a[1])*t
            points.append(project(lon,lat,max(0,sample(lon,lat))+3))
    lon,lat=coordinates[-1];points.append(project(lon,lat,max(0,sample(lon,lat))+3))
    guides.append({'id':str(f['id']),'coast':f['tags'].get('natural')=='coastline','points':points})
data={'columns':columns,'rows':rows,'vertices':vertices,'guides':guides}
out=Path('unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanTerrain.json')
out.write_text(json.dumps(data,separators=(',',':')),encoding='utf-8')
meta={'source':'Mapzen Terrain Tiles / Skadi via AWS','accessedAt':datetime.now(timezone.utc).isoformat(),
      'geometryInputFiles':geo['geometryInputFiles'],'supplementalWayIds':geo['supplementalWayIds'],
      'urls':[f'https://elevation-tiles-prod.s3.amazonaws.com/skadi/N35/N35E{lon}.hgt.gz' for lon in [128,129]],
      'formatSource':'https://github.com/tilezen/joerd/blob/master/docs/formats.md',
      'attributionSource':'https://github.com/tilezen/joerd/blob/master/docs/attribution.md',
      'credits':'Mapzen; SRTM and GMTED2010 data courtesy of USGS; ETOPO1 NOAA. Exact source mix per sample not verified.',
      'sourceSamplesPerDegree':3600,'sourceVerticalDatum':'WGS84/EGM96 geoid, metres (Skadi documentation)',
      'outputGrid':[columns,rows],'bounds':[west,south,east,north],
      'heightRange':[min(p['y'] for p in vertices),max(p['y'] for p in vertices)],
      'voidSamplesEncountered':0,'horizontalCompression':1,'verticalExaggeration':1,
      'guideCount':len(guides),'omittedBridgeTunnelWayIds':omitted,
      'limitations':['Regional DEM, not surveyed road surface or current terrain guarantee',
                     'Bilinear resampling to roughly 75-80 m grid',
                     'Roads drawn as terrain-following guides, not driveable surfaces',
                     'Bridge/tunnel ways omitted to avoid falsely inferring their heights',
                     'Sea displayed at zero; no shoreline correction or tides']}
Path('docs/concepts/busan-terrain-provenance.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:meta[k] for k in ['outputGrid','heightRange','guideCount','voidSamplesEncountered']}))
