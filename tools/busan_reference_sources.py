"""Load reference geometry; supplemental roads do not certify legal routes."""
import json
from pathlib import Path

def load_reference():
    root=Path(__file__).resolve().parents[1]
    base='docs/concepts/busan-major-road-geography.json'
    supplements=['docs/concepts/busan-mountain-connectors.json',
                 'docs/concepts/busan-gupyeong-reference-connectors.json']
    data=json.loads((root/base).read_text(encoding='utf-8'))
    ids={f['id'] for f in data['features']}
    positions={n:p for f in data['features'] for n,p in zip(f.get('nodeIds',[]),f['coordinates'])}
    supplemental_ids=[]
    for supplement in supplements:
        extra=json.loads((root/supplement).read_text(encoding='utf-8'))
        for f in extra['features']:
            if f['id'] in ids:raise ValueError('Duplicate supplemental way')
            if len(f['nodeIds'])!=len(f['coordinates']):
                raise ValueError('Supplemental node/coordinate count mismatch')
            for n,p in zip(f['nodeIds'],f['coordinates']):
                if n in positions and positions[n]!=p:raise ValueError('Conflicting shared node')
                positions[n]=p
            data['features'].append(f);ids.add(f['id']);supplemental_ids.append(f['id'])
    data['geometryInputFiles']=[base,*supplements]
    data['supplementalWayIds']=supplemental_ids
    return data
