"""Refresh endpoint way membership; do not infer legal intersection movements."""
import concurrent.futures
import datetime
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path('C:/c/Github/PleosDemo-local-backups/busan-research')

def inspect_endpoint(item):
    side, node = item
    url = f'https://api.openstreetmap.org/api/0.6/node/{node}/ways'
    request = urllib.request.Request(url, headers={'User-Agent': 'BusanMapReferenceAudit/1.0'})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
    cache = CACHE / f'jagalchi-{side}-endpoint-ways.xml'
    cache.write_bytes(raw)
    ways = []
    for way in ET.fromstring(raw).findall('way'):
        nodes = [nd.attrib['ref'] for nd in way.findall('nd')]
        assert node in nodes
        tags = {tag.attrib['k']: tag.attrib['v'] for tag in way.findall('tag')}
        positions = [i for i, value in enumerate(nodes) if value == node]
        ways.append({'wayId': int(way.attrib['id']), 'tags': tags,
                     'nodePositions': positions, 'nodeCount': len(nodes),
                     'adjacentNodeIds': sorted({nodes[j] for i in positions
                         for j in (i-1, i+1) if 0 <= j < len(nodes)}),
                     'endpointRole': 'start' if nodes[0] == node else 'end' if nodes[-1] == node else 'interior'})
    return {'side': side, 'nodeId': node, 'sourceUrl': url,
            'retrievedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'cacheFile': str(cache), 'ways': ways}

if __name__ == '__main__':
    dossier_path = ROOT / 'docs/busan-jagalchi-corridor.json'
    dossier = json.loads(dossier_path.read_text(encoding='utf-8'))
    endpoints = [('west', dossier['nodeIds'][0]), ('east', dossier['nodeIds'][-1])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(inspect_endpoint, endpoints))
    dossier['endpointSourceAudit'] = {'researchSection': 93, 'endpoints': results,
        'legalTurnsVerified': False, 'physicalGeometryVerified': False,
        'limitations': 'Shared source nodes only. No turn relations, signal phases, lane geometry or current vehicle access verified.'}
    dossier_path.write_text(json.dumps(dossier, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    for result in results:
        print(result['side'], result['nodeId'], [(w['wayId'], w['tags'].get('name'), w['tags'].get('highway'), w['endpointRole']) for w in result['ways']])
