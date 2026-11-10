"""Index source-tag transitions along existing candidate routes for field review.

This is a research queue, not a declaration that a route is driveable.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
geo = json.loads((ROOT / 'docs/concepts/busan-major-road-geography.json').read_text(encoding='utf-8'))
audit = json.loads((ROOT / 'docs/busan-road-connectivity-audit.json').read_text(encoding='utf-8'))
features = {f['id']: f for f in geo['features']}

def structure(tags):
    if tags.get('tunnel') not in (None, 'no'):
        return 'tunnel'
    if tags.get('bridge') not in (None, 'no'):
        return 'bridge'
    return 'unclassified_surface'

def description(f):
    t = f['tags']
    return {'wayId': f['id'], 'name': t.get('name'), 'structureTag': structure(t),
            'lanesTag': t.get('lanes'), 'layerTag': t.get('layer'),
            'onewayTag': t.get('oneway'), 'highwayTag': t.get('highway')}

routes = []
for key, label in [('viaGwanganBridgeOutboundThroughCandidate', '해운대→다대포 (서측 고가 통과 후보)'),
                   ('viaGwanganBridgeReturnThroughCandidate', '다대포→해운대 (교량·지하 통과 후보)')]:
    route = audit[key]
    if not route['candidateFound']:
        raise ValueError('Missing candidate route: ' + key)
    ways = [features[i] for i in route['wayIds']]
    transitions = []
    groups = []
    for f in ways:
        d = description(f)
        group_key = (d['name'], d['structureTag'])
        if not groups or groups[-1]['key'] != group_key:
            groups.append({'key': group_key, 'name': d['name'],
                           'structureTag': d['structureTag'], 'wayIds': []})
        groups[-1]['wayIds'].append(f['id'])
    for index, (a, b) in enumerate(zip(ways, ways[1:])):
        common = set(a['nodeIds']) & set(b['nodeIds'])
        if not common:
            raise ValueError(f'No shared node: {a["id"]}, {b["id"]}')
        at, bt = a['tags'], b['tags']
        reasons = []
        if structure(at) != structure(bt):
            reasons.append('structure_tag_change')
        if at.get('lanes') and bt.get('lanes') and at['lanes'] != bt['lanes']:
            reasons.append('lane_count_tag_change')
        if at.get('layer') != bt.get('layer'):
            reasons.append('layer_tag_change_not_measured_height')
        if at.get('highway', '').endswith('_link') != bt.get('highway', '').endswith('_link'):
            reasons.append('ramp_class_transition')
        if not reasons:
            continue
        points = [{'nodeId': n, 'lonLat': a['coordinates'][a['nodeIds'].index(n)]}
                  for n in sorted(common)]
        transitions.append({'id': f'{key}-{index+1:03}', 'routeWayIndex': index,
                            'before': description(a), 'after': description(b),
                            'reasons': reasons, 'sharedNodeCandidates': points,
                            'uniqueSharedNode': len(points) == 1,
                            'streetviewVerified': False,
                            'review': '실제 구조, 방향별 차선과 접속 확인'})
    for g in groups:
        del g['key']
    routes.append({'id': key, 'label': label, 'candidateLengthMetres': route['lengthMetres'],
                   'corridorGroups': groups, 'transitions': transitions})

report = {'status': 'research_queue_not_verified_connections',
          'sources': ['concepts/busan-major-road-geography.json', 'busan-road-connectivity-audit.json'],
          'policy': ['Shared OSM nodes only; crossing lines do not connect.',
                     'Tag changes are inspection candidates, not observed physical transitions.',
                     'Absent bridge/tunnel tags do not prove a surface road.',
                     'Layer tags are not measured heights.',
                     'No turn-restriction or lane-connector validation.',
                     'Ambiguous shared nodes remain candidates, not a selected junction.'],
          'scope': 'Two coastal candidate routes; urban and mountain branches remain separate research scope.',
          'routes': routes}
out = ROOT / 'docs/busan-coastal-transition-review.json'
out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
lines = ['# 부산 해안 주요 경로 구조 전환 조사표', '',
         '실제 주행 경로 확정본이 아니다. 기존 OSM 경로 후보를 따라 교량·지하·차로 태그가 바뀌는 곳을 추출했다.',
         '거리뷰 확인 전이며, 무태그 구간은 지상으로 단정하지 않는다. 서면·황령산·대표 골목 조사는 별도 범위로 유지한다.', '']
labels = {'bridge': '교량 태그', 'tunnel': '지하 태그', 'unclassified_surface': '구조 미분류'}
for r in routes:
    lines.extend(['## ' + r['label'], '', '| 순서 | 도로명 | 구조 근거 | 원본 선형 |', '|---|---|---|---|'])
    for i, g in enumerate(r['corridorGroups'], 1):
        lines.append(f'| {i} | {g["name"] or "이름 없음"} | {labels[g["structureTag"]]} | ' + ', '.join(str(x) for x in g['wayIds']) + ' |')
    lines.extend(['', '### 우선 관찰 지점', '', '| 식별자 | 전환 | 확인할 태그 변화 | 후보 좌표 (경도, 위도) |', '|---|---|---|---|'])
    for t in r['transitions']:
        coords = '; '.join(', '.join(str(v) for v in p['lonLat']) for p in t['sharedNodeCandidates'])
        changes = []
        for field, title in [('structureTag', '구조'), ('lanesTag', '차로'), ('layerTag', '층 태그'), ('highwayTag', '도로 분류')]:
            if t['before'][field] != t['after'][field]:
                changes.append(f'{title}: {t["before"][field]} → {t["after"][field]}')
        lines.append(f'| {t["id"]} | {t["before"]["wayId"]} → {t["after"]["wayId"]} | ' + '; '.join(changes) + f' | {coords} |')
    lines.append('')
(ROOT / 'docs/busan-coastal-transition-review.md').write_text('\n'.join(lines), encoding='utf-8')
print(json.dumps({r['id']: {'groups': len(r['corridorGroups']), 'transitions': len(r['transitions']),
                          'ambiguousSharedNodes': sum(not t['uniqueSharedNode'] for t in r['transitions'])}
                  for r in routes}))
