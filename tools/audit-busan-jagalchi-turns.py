"""Query source relations for endpoint nodes and incident ways, including via ways."""
import concurrent.futures
import datetime
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path('C:/c/Github/PleosDemo-local-backups/busan-research')

def query(item):
    kind, identifier = item
    url = f'https://api.openstreetmap.org/api/0.6/{kind}/{identifier}/relations'
    request = urllib.request.Request(url, headers={'User-Agent': 'BusanMapReferenceAudit/1.0'})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
    cache = CACHE / f'jagalchi-{kind}-{identifier}-relations.xml'
    cache.write_bytes(raw)
    relations = []
    for relation in ET.fromstring(raw).findall('relation'):
        tags = {t.attrib['k']: t.attrib['v'] for t in relation.findall('tag')}
        if tags.get('type') == 'restriction':
            relations.append({'id': relation.attrib['id'], 'tags': tags,
                              'members': [dict(m.attrib) for m in relation.findall('member')]})
    return {'sourceUrl': url, 'cacheFile': str(cache),
            'retrievedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'restrictionRelations': relations}

if __name__ == '__main__':
    path = ROOT / 'docs/busan-jagalchi-corridor.json'
    dossier = json.loads(path.read_text(encoding='utf-8'))
    endpoints = dossier['endpointSourceAudit']['endpoints']
    items = {('node', endpoint['nodeId']) for endpoint in endpoints}
    items.update(('way', str(way['wayId'])) for endpoint in endpoints for way in endpoint['ways'])
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(query, sorted(items)))
    unique = {r['id']: r for result in results for r in result['restrictionRelations']}
    dossier['endpointRestrictionAudit'] = {'researchSection': 94, 'queries': results,
        'uniqueRestrictionRelations': list(unique.values()),
        'legalTurnsVerified': False,
        'limitations': 'Relations referencing incident ways may apply elsewhere. Missing restrictions do not prove permitted turns. Source data is not an official traffic regulation.'}
    path.write_text(json.dumps(dossier, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'queryCount': len(results), 'restrictions': list(unique.values())}, ensure_ascii=False, indent=2))
