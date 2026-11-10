# 부산 해안 주요 경로 구조 전환 조사표

실제 주행 경로 확정본이 아니다. 기존 OSM 경로 후보를 따라 교량·지하·차로 태그가 바뀌는 곳을 추출했다.
거리뷰 확인 전이며, 무태그 구간은 지상으로 단정하지 않는다. 서면·황령산·대표 골목 조사는 별도 범위로 유지한다.

## 해운대→다대포 (서측 고가 통과 후보)

| 순서 | 도로명 | 구조 근거 | 원본 선형 |
|---|---|---|---|
| 1 | 해운대해변로 | 구조 미분류 | 627350922 |
| 2 | 이름 없음 | 구조 미분류 | 627350920 |
| 3 | 동백로 | 구조 미분류 | 239279167 |
| 4 | 이름 없음 | 구조 미분류 | 37397498 |
| 5 | 해운대로 | 구조 미분류 | 580271663, 1494558449, 1494558450, 1494558452, 548310823, 1494558453, 1307405370, 1494558455, 1307405223, 1009817529, 1494558456 |
| 6 | APEC로 | 구조 미분류 | 953356574 |
| 7 | 해운대로 | 구조 미분류 | 1494558457, 1009817532, 1009817531 |
| 8 | 해운대로394번길 | 구조 미분류 | 37398563, 511894546 |
| 9 | 이름 없음 | 구조 미분류 | 382760161 |
| 10 | 이름 없음 | 교량 태그 | 164606042, 511890774 |
| 11 | 광안대로 | 교량 태그 | 382760168, 382760156, 580959059, 580959067, 382760546 |
| 12 | 이름 없음 | 교량 태그 | 203971519 |
| 13 | 이름 없음 | 구조 미분류 | 382760164, 77488333 |
| 14 | 대연고가도로 | 구조 미분류 | 511890777 |
| 15 | 대연고가도로 | 교량 태그 | 77488347 |
| 16 | 대연고가도로 | 구조 미분류 | 77488352 |
| 17 | 신선로 | 구조 미분류 | 382760150 |
| 18 | 이름 없음 | 구조 미분류 | 506755493 |
| 19 | 신선로 | 구조 미분류 | 471302274 |
| 20 | 신선대지하도로 | 지하 태그 | 506566972 |
| 21 | 신선대지하도로 | 구조 미분류 | 165395422, 1571499164 |
| 22 | 부산항대교접속고가도로 | 교량 태그 | 506566959, 511890787, 374785494, 726084114, 511890793 |
| 23 | 이름 없음 | 교량 태그 | 921980385, 800593500, 800593501, 165386536 |
| 24 | 이름 없음 | 구조 미분류 | 1357168917, 1357168919 |
| 25 | 충무대로 | 구조 미분류 | 1379363243, 511894556 |
| 26 | 감천로 | 구조 미분류 | 511894558, 795662493, 933949706, 1550934166, 1550934165, 1144632779, 1550934167 |
| 27 | 을숙도대로 | 구조 미분류 | 1409934771, 1409934770, 1409934769, 666175298, 1409932033, 1409932034, 1409932035, 1409932036, 1409932037, 1409932038, 1150052940, 1154189393, 666175299 |
| 28 | 다대로 | 구조 미분류 | 1371422624, 1371422623, 1371422625, 796477806, 1390741825, 1352322449, 796477807, 796477804, 796477805, 1453071715 |

### 우선 관찰 지점

| 식별자 | 전환 | 확인할 태그 변화 | 후보 좌표 (경도, 위도) |
|---|---|---|---|
| viaGwanganBridgeOutboundThroughCandidate-001 | 627350922 → 627350920 | 차로: 6 → None; 도로 분류: secondary → secondary_link | 129.1526721, 35.1580836 |
| viaGwanganBridgeOutboundThroughCandidate-002 | 627350920 → 239279167 | 차로: None → 4; 도로 분류: secondary_link → secondary | 129.1518727, 35.158446 |
| viaGwanganBridgeOutboundThroughCandidate-021 | 511894546 → 382760161 | 차로: None → 1; 도로 분류: secondary → trunk_link | 129.1385652, 35.1674256 |
| viaGwanganBridgeOutboundThroughCandidate-022 | 382760161 → 164606042 | 구조: unclassified_surface → bridge; 층 태그: None → 1 | 129.1384479, 35.1671784 |
| viaGwanganBridgeOutboundThroughCandidate-023 | 164606042 → 511890774 | 차로: 1 → 2; 층 태그: 1 → 2; 도로 분류: trunk_link → trunk | 129.135213, 35.1647074 |
| viaGwanganBridgeOutboundThroughCandidate-024 | 511890774 → 382760168 | 층 태그: 2 → 3 | 129.134438, 35.1606289 |
| viaGwanganBridgeOutboundThroughCandidate-025 | 382760168 → 382760156 | 차로: 2 → 4; 층 태그: 3 → 2 | 129.1358012, 35.1588261 |
| viaGwanganBridgeOutboundThroughCandidate-028 | 580959067 → 382760546 | 차로: 4 → 2 | 129.1195487, 35.1372168 |
| viaGwanganBridgeOutboundThroughCandidate-029 | 382760546 → 203971519 | 차로: 2 → 4; 층 태그: 2 → 1 | 129.1122319, 35.1359912 |
| viaGwanganBridgeOutboundThroughCandidate-030 | 203971519 → 382760164 | 구조: bridge → unclassified_surface; 차로: 4 → 2; 층 태그: 1 → None | 129.1097601, 35.1343977 |
| viaGwanganBridgeOutboundThroughCandidate-033 | 511890777 → 77488347 | 구조: unclassified_surface → bridge; 층 태그: None → 1 | 129.1071597, 35.1313995 |
| viaGwanganBridgeOutboundThroughCandidate-034 | 77488347 → 77488352 | 구조: bridge → unclassified_surface; 층 태그: 1 → None | 129.103961, 35.1287181 |
| viaGwanganBridgeOutboundThroughCandidate-038 | 471302274 → 506566972 | 구조: unclassified_surface → tunnel; 층 태그: None → -1 | 129.0997322, 35.1243067 |
| viaGwanganBridgeOutboundThroughCandidate-039 | 506566972 → 165395422 | 구조: tunnel → unclassified_surface; 층 태그: -1 → None | 129.0953683, 35.1118414 |
| viaGwanganBridgeOutboundThroughCandidate-041 | 1571499164 → 506566959 | 구조: unclassified_surface → bridge; 층 태그: None → 1 | 129.0934846, 35.1102218 |
| viaGwanganBridgeOutboundThroughCandidate-042 | 506566959 → 511890787 | 층 태그: 1 → 2 | 129.0826471, 35.1087256 |
| viaGwanganBridgeOutboundThroughCandidate-050 | 165386536 → 1357168917 | 구조: bridge → unclassified_surface; 차로: 1 → None; 층 태그: 2 → None | 129.0225932, 35.0797274 |
| viaGwanganBridgeOutboundThroughCandidate-055 | 511894558 → 795662493 | 차로: 4 → 8 | 129.0178587, 35.0794692 |
| viaGwanganBridgeOutboundThroughCandidate-073 | 1154189393 → 666175299 | 차로: 4 → 3 | 128.9830546, 35.0850269 |
| viaGwanganBridgeOutboundThroughCandidate-081 | 796477807 → 796477804 | 차로: 6 → 5 | 128.9709548, 35.0530123 |
| viaGwanganBridgeOutboundThroughCandidate-082 | 796477804 → 796477805 | 차로: 5 → 6 | 128.9709218, 35.0519231 |
| viaGwanganBridgeOutboundThroughCandidate-083 | 796477805 → 1453071715 | 차로: 6 → 7 | 128.9701339, 35.0495795 |

## 다대포→해운대 (교량·지하 통과 후보)

| 순서 | 도로명 | 구조 근거 | 원본 선형 |
|---|---|---|---|
| 1 | 다대로 | 구조 미분류 | 1453071715, 796477805, 796477804, 796477807, 1352322449, 1390741825, 796477806, 1371422625, 1371422623, 1371422624 |
| 2 | 이름 없음 | 구조 미분류 | 1352322467 |
| 3 | 을숙도대로 | 구조 미분류 | 37398831, 1150052941, 795539146, 1150052933 |
| 4 | 이름 없음 | 구조 미분류 | 1150052937 |
| 5 | 감천지하차도 | 구조 미분류 | 680031472 |
| 6 | 감천지하차도 | 지하 태그 | 795662495 |
| 7 | 천마지하도로 | 지하 태그 | 666175300 |
| 8 | 이름 없음 | 교량 태그 | 520483445, 1546869065, 117608568, 165395423, 800593499, 800593498 |
| 9 | 부산항대교접속고가도로 | 교량 태그 | 374785779, 726084113, 511890791, 374785330, 511890789 |
| 10 | 신선대지하도로 | 구조 미분류 | 506566957 |
| 11 | 신선대지하도로 | 지하 태그 | 506566974 |
| 12 | 이름 없음 | 구조 미분류 | 506566976, 506755494 |
| 13 | 대연고가도로 | 구조 미분류 | 506755491 |
| 14 | 대연고가도로 | 교량 태그 | 382760175 |
| 15 | 대연고가도로 | 구조 미분류 | 382760169 |
| 16 | 이름 없음 | 구조 미분류 | 382760166 |
| 17 | 이름 없음 | 교량 태그 | 374567857 |
| 18 | 광안대로 | 교량 태그 | 382760547, 1180482804, 580959068, 580959066, 164606888, 382760148 |
| 19 | 이름 없음 | 교량 태그 | 382760145, 164606041 |
| 20 | 이름 없음 | 구조 미분류 | 489850849, 511894545 |
| 21 | 해운대로 | 구조 미분류 | 1494561923, 1409934773, 1409934774, 1409934775, 1494558451, 1476056917, 1409934776, 1476056916 |
| 22 | 동백로 | 구조 미분류 | 975133349, 239279167, 1418256964 |
| 23 | 해운대해변로 | 구조 미분류 | 1126003976, 627350922 |

### 우선 관찰 지점

| 식별자 | 전환 | 확인할 태그 변화 | 후보 좌표 (경도, 위도) |
|---|---|---|---|
| viaGwanganBridgeReturnThroughCandidate-001 | 1453071715 → 796477805 | 차로: 7 → 6 | 128.9701339, 35.0495795 |
| viaGwanganBridgeReturnThroughCandidate-002 | 796477805 → 796477804 | 차로: 6 → 5 | 128.9709218, 35.0519231 |
| viaGwanganBridgeReturnThroughCandidate-003 | 796477804 → 796477807 | 차로: 5 → 6 | 128.9709548, 35.0530123 |
| viaGwanganBridgeReturnThroughCandidate-010 | 1371422624 → 1352322467 | 도로 분류: secondary → secondary_link | 128.9773883, 35.084693 |
| viaGwanganBridgeReturnThroughCandidate-011 | 1352322467 → 37398831 | 차로: None → 4; 도로 분류: secondary_link → secondary | 128.9778831, 35.0850422 |
| viaGwanganBridgeReturnThroughCandidate-015 | 1150052933 → 1150052937 | 도로 분류: secondary → trunk_link | 128.9927632, 35.0849126 |
| viaGwanganBridgeReturnThroughCandidate-016 | 1150052937 → 680031472 | 도로 분류: trunk_link → trunk | 128.9928802, 35.0850071 |
| viaGwanganBridgeReturnThroughCandidate-017 | 680031472 → 795662495 | 구조: unclassified_surface → tunnel; 층 태그: None → -1 | 128.996627, 35.0862417 |
| viaGwanganBridgeReturnThroughCandidate-019 | 666175300 → 520483445 | 구조: tunnel → bridge; 차로: None → 2; 층 태그: -1 → 2 | 129.0209121, 35.0802261 |
| viaGwanganBridgeReturnThroughCandidate-020 | 520483445 → 1546869065 | 차로: 2 → 4 | 129.0261884, 35.0788323 |
| viaGwanganBridgeReturnThroughCandidate-021 | 1546869065 → 117608568 | 차로: 4 → 3 | 129.0265999, 35.0788915 |
| viaGwanganBridgeReturnThroughCandidate-026 | 374785779 → 726084113 | 차로: 2 → 3 | 129.0613692, 35.1025297 |
| viaGwanganBridgeReturnThroughCandidate-029 | 374785330 → 511890789 | 층 태그: 2 → 1 | 129.0824791, 35.1086225 |
| viaGwanganBridgeReturnThroughCandidate-030 | 511890789 → 506566957 | 구조: bridge → unclassified_surface; 차로: None → 2; 층 태그: 1 → 2 | 129.0935811, 35.1101472 |
| viaGwanganBridgeReturnThroughCandidate-031 | 506566957 → 506566974 | 구조: unclassified_surface → tunnel; 층 태그: 2 → -1 | 129.095469, 35.1117984 |
| viaGwanganBridgeReturnThroughCandidate-032 | 506566974 → 506566976 | 구조: tunnel → unclassified_surface; 차로: 2 → None; 층 태그: -1 → None | 129.099816, 35.1242894 |
| viaGwanganBridgeReturnThroughCandidate-035 | 506755491 → 382760175 | 구조: unclassified_surface → bridge; 층 태그: None → 1 | 129.1040119, 35.1286647 |
| viaGwanganBridgeReturnThroughCandidate-036 | 382760175 → 382760169 | 구조: bridge → unclassified_surface; 층 태그: 1 → None | 129.1072365, 35.131358 |
| viaGwanganBridgeReturnThroughCandidate-038 | 382760166 → 374567857 | 구조: unclassified_surface → bridge; 층 태그: None → 1 | 129.1098513, 35.1343535 |
| viaGwanganBridgeReturnThroughCandidate-040 | 382760547 → 1180482804 | 차로: 2 → 4 | 129.1192373, 35.1369717 |
| viaGwanganBridgeReturnThroughCandidate-044 | 164606888 → 382760148 | 차로: 4 → 2 | 129.1350659, 35.1597606 |
| viaGwanganBridgeReturnThroughCandidate-045 | 382760148 → 382760145 | 층 태그: 1 → 2 | 129.13396, 35.161667 |
| viaGwanganBridgeReturnThroughCandidate-046 | 382760145 → 164606041 | 차로: 2 → 1; 층 태그: 2 → 1; 도로 분류: trunk → trunk_link | 129.13657, 35.1652219 |
| viaGwanganBridgeReturnThroughCandidate-047 | 164606041 → 489850849 | 구조: bridge → unclassified_surface | 129.1390131, 35.1675989 |
| viaGwanganBridgeReturnThroughCandidate-048 | 489850849 → 511894545 | 차로: 1 → None; 층 태그: 1 → None; 도로 분류: trunk_link → secondary_link | 129.1391425, 35.1679367 |
| viaGwanganBridgeReturnThroughCandidate-049 | 511894545 → 1494561923 | 도로 분류: secondary_link → secondary | 129.1395522, 35.1682339 |
| viaGwanganBridgeReturnThroughCandidate-055 | 1476056917 → 1409934776 | 차로: 3 → 4 | 129.1448264, 35.1629359 |
| viaGwanganBridgeReturnThroughCandidate-058 | 975133349 → 239279167 | 차로: 2 → 4 | 129.1493012, 35.1602085 |
