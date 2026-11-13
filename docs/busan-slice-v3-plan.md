# 부산 슬라이스 v3 계획: 골목, 끊긴 길, 차종, 조작, 실사감

작성 2026-11-09. v2 계획(`docs/busan-slice-v2-plan.md`)과 `implementation-notes.md` Update 1~5 위에 쌓는다. 설계 검토(architect) 지적을 반영한 판이다.

## 사용자 요청

1. 차종 추가
2. 골목으로도 들어갈 수 있게
3. 중간에 길이 끊기던데 해결
4. 새로 뜬 조작 안내 팝업 안 보이게
5. 제동이 Space인데 원래 S 아닌가
6. (상시) 매 턴 퀄리티를 올린다. 실사 느낌으로

## 확인된 원인

| 증상 | 원인 (근거) |
|---|---|
| 골목 진입 불가 | `highway=service`를 전부 제외. OSM 캐시에 1,084개 76km, 코스 450m 안에 28.5km. 그중 1,030개는 하위 태그가 없어 골목과 단지 내부 도로가 구분되지 않는다. 둘 다 포함한다 |
| 길 끊김 | `tools/check-busan-network.py` 기준 인위적 막다른 끝 74곳, 도달 불가 도로 7개. 원인 목록은 B절 |
| 코스 옆 조각 도로 | 코스와 나란한 반대 차로가 정점별 트리밍(`d < half + 2`)으로 평행사변형 조각이 됨(7000,4890 위에서 찍은 화면) |
| 도로 옆 빈 땅 | OSM 건물이 없는 넓은 구역. infill은 코스 옆에만 있음(s=1650 화면) |
| 후진 불가 | 키 입력 없음. `ToggleDirection`은 숨겨진 HUD 버튼뿐 |
| 조작 팝업 | `DriveAssist.showGuide = true` |
| Space 제동 | `KeyboardInputSource` 기본값. `PracticeProjectValidation`이 **새 컴포넌트의 기본값**을 W/Space로 고정하므로 주차 씬 규약이다. 부산 씬에서만 바꾼다 |
| 차종 부족 | 트럭, 투싼, i30뿐. Azera 153k 제외, Porter는 "출처 미확인"으로 제외했으나 `ParkingContext20261105/PorterData/CREDITS.txt`에 max7th CC BY 4.0 출처가 있다. Ioniq 5, LOD1 미사용 |
| 차량 부하 | 차 한 대가 렌더러 최대 79개. 주차 42대가 Azera 153k를 포함해 추정 3.4M 트라이앵글(`BusanSliceBridge.cs:196` 필터가 Azera를 통과시킴). 측정치는 아니므로 재측정한다 |

## 불변 조건

- `_Parkside` 안에서 수정 가능한 파일은 기존과 같이 `VehicleController.cs`와 빌드 목록뿐이다. 주차 씬 동작, 프리팹, 검증기 변경 금지. `VehicleController` 신규 동작은 `groundFollow` 켠 경우에만 적용되어야 한다.
- 커밋, 푸시 금지. `tools/prepare-busan-slice-buildings.py`(낡음)는 건드리지 않는다.
- 코스 형상과 점프 위치를 움직이지 않는다: `pinned`, `node_ways`(지금 service 제외 기준) 계산을 동결한다. `totalLengthMetres` 9839.5와 점프 s 값이 그대로여야 한다.
- 실제 상호명, 로드뷰 이미지 복제 금지. 새로 쓰는 모델(Porter, Ioniq 5, Azera LOD1)의 출처를 `docs/team-handoff.md`에 기록한다.
- OSM을 재수집하지 않는다. 캐시 범위는 코스 bbox 기준 서 583m, 남 700m, 북 746m, 동 1640m다.
- 스크립트로 쓰는 파일은 BOM 없는 UTF-8.

## 단계 1: 사용자 요청 (A, B, C)

### A. 조작

신규 `Assets/BusanEnvironment/Scripts/DriveKeyboardSource.cs` : `Parkside.Input.VehicleInputSource`.

- 입력: 가속 W/↑, 제동 S/↓/Space, 조향 ←/→/A/D.
- 스냅샷 필드는 `KeyboardInputSource.CreateSnapshot`과 동일(schemaVersion 1, active, allowed, realGear 4, realSpeedMps 0, age 0, 조향각 ±35도, source "KEYBOARD PREVIEW").
- 자동 후진: S 또는 ↓ 전용(Space는 제동만). 정지 상태(< 0.3 m/s)에서 **새로 누르면 즉시**, 눌러서 멈춘 뒤 **계속 누르면 0.8초 후** 후진 전환. 후진 중 S는 throttle 0.14(약 11km/h), W는 brake. 후진 정지 상태에서 W도 같은 규칙으로 전진 복귀.
- 방향은 `vehicle.IsReversing`에서 읽는다(복제 상태 금지). 전환은 `vehicle.ToggleDirection()`만, `GameManager.ToggleDirection`은 일시정지하므로 쓰지 않는다. `gameManager.IsRunning && !assist.AutoDriving`일 때만 전환한다.
- 로직은 키 읽기와 분리해 `public InputSnapshot Evaluate(bool accel, bool brake, bool brakeOnly, bool left, bool right, float dt)`로 두어 테스트에서 직접 호출한다. 수신기 폴링은 10Hz다.
- `Connect/Disconnect/ReadSnapshot` 계약은 `KeyboardInputSource`와 동일(미연결 시 예외, Android에서 Connect 예외).
- Builder: `TweakScene`에서 `VehicleInputReceiver.desktopSource`를 새 소스로 교체. `androidSource` 유지. 기존 `KeyboardInputSource` 컴포넌트는 남기되 수신기에서 분리.
- `DriveAssist`: `showGuide` 기본 false, 문구 갱신("W 가속  S 제동/후진 ..."), G로 표시 가능. `BeginAutoDrive`에서 후진이면 전진 복구(`EndAutoDrive`의 `SetSpeed`가 후진 상태로 22m/s를 낼 수 있다).
- `VehicleController.FollowGround`의 슬라이드 부호 수정: `moved.normalized * (direction >= 0 ? half : -half)` → `moved.normalized * half`(이동 벡터는 이미 후진 방향이다). `groundFollow` 전용 경로라 주차 씬 영향 없음.
- `maxLateralAcceleration` 씬 값 6 → 8(30km/h 회전 반경 11.57m → 8.68m). 수용 기준은 "15km/h에서 골목 입구 진입 가능"이다(반경 4.72m). 이 값은 20km/h 위에서만 작동한다.

### B. 도로망 (`tools/prepare-busan-slice.py`)

**처리 순서(순환 의존 제거):** 원본 건물 footprint 거리장 → way 선택과 class 6 필터 → 코스 부착 합성 끝점 → 가지치기 → 교차 분할 → 높이 해석 → 리본, junction, mouths → corridor → ground → occ → 건물 → infill.

1. **반경**: `NEAR` 450 → 520m. 도로 보존 상한은 `NEAR + 60` → 550m(캐시 경계에서 33m 안쪽). `GROUND_MARGIN` 700 유지. `TweakScene`의 `practiceBounds`와 `driveBounds`는 코스 bbox가 아니라 **도로망 전체 범위 + 150m**로 계산한다(지금 값이면 도로 위에서 강제 복귀될 수 있다).
2. **도로 종류**: `service`를 class 6(기본 폭 5m)으로 추가. `service` 태그가 `parking_aisle`, `driveway`, `drive-through`, `emergency_access`인 것은 제외. `trunk_link`는 `toll`, `layer`, `bridge`, `tunnel`이 없을 때만 class 5로 포함. `trunk`는 제외 유지(거의 `expressway=yes`).
3. **코스 way 나머지**: way 단위 제외를 없애고 코스 간선(방향 무관)만 뺀다.
4. **고가**: piece 전체가 아니라 고가 코스 노드에 닿는 간선만 버린다. 고가 판정 기준을 3m(gen:393)와 8m(gen:378)로 나누지 말고 `elevated`(8m) 하나로 통일한다.
5. **코스 리본 트리밍**: 판정을 `d < half + 2`에서 `d < half - 0.5`로 좁힌다. 나란히 달리는 도로는 조각내지 않는다: 표본의 절반 이상이 리본 안이면 그 구간을 통째로 버리고, 아니면 유지. 잘린 끝은 코스에 **합성 끝점**으로 붙인다.
6. **합성 끝점**: 코스 노드에 붙지 않은 도로 끝을 코스 중심선에 투영해 연장하고, 코스 가장자리에서 flush로 자른 뒤 코스 높이에 고정한다. fillet으로 사라진 코스 노드(14도 이상, 비고정)에 붙던 도로도 이 경로로 처리한다. 코스 첫, 끝 노드에 붙은 도로는 자르지 않고 직진 연결한다.
7. **입구 목록 출력**: 생성기가 `net.mouths`를 `{x,y,z,half,cls,dx,dz,ci}`로 출력하고 빌더는 이를 읽는다(지금은 15m 표본까지의 거리로 추정해 합성 끝점을 놓친다).
8. **골목과 건물**: 건물 변을 0.5m 간격으로 표본화한 `cKDTree`와 `MplPath.contains_points`로 정확한 거리를 구한다(2m raster는 양자화되어 판정 불가). class 6 간선의 2m 간격 표본 최소 여유 c가 2.2m 미만이면 그 간선만 버리고, 아니면 도로별 폭 `clamp(2c - 0.4, 4.0, 6.0)`. gen:562의 `max(4.0)`과 일치한다. class 6은 건물을 지우는 occupancy에 넣지 않고 infill 차단에만 쓴다. `removedOverlapRoad`가 늘면 안 된다.
9. **입구 나팔**: class 6의 코스 또는 큰 도로 쪽 끝은 8m에 걸쳐 폭을 최소 7m로 벌린다(건물에 닿지 않는 범위). 15km/h 진입을 쉽게 한다.
10. **연결 조각 보존**: 짧은 조각 삭제(gen:582, 589), 최장 구간만 유지(gen:474-486)가 연결을 끊지 않게 한다. 짧아도 양 끝이 교차로면 유지하고, 반경 밖으로 나갔다 들어오는 구간은 재진입 구간도 유지한다.
11. **가지치기**: 끝점 차수 1을 반복 제거하되, OSM 전체 그래프에서도 이웃이 1개인 진짜 막다른 끝이고 길이 ≥ 12m이면 남긴다. 코스와 연결되지 않은 컴포넌트는 제거한다.
12. **간선 폐쇄 표시**: 가지치기로 사라질 class ≤ 1 도로는 마지막 교차로에서 최대 40m만 남기고 `net.closures`에 `{x,y,z,dx,dz,w}`로 기록한다. 빌더가 주황-흰 PE 방호벽과 러버콘(`ParkingLotEnvironment/Meshes/0000_Traffic_cone.asset` 계열 재사용 가능)을 놓는다.
13. **fillet 안전**: 도로 폭 대비 반경 2.3m 미만이면 fillet 대신 정점을 단순화해 리본이 접히지 않게 한다.
14. **교통 경로**: corridor 대상 class ≤ 2, 코스 520m 이내. `corridorCars` 10 → 14, `poolSize` 30 → 34.
15. **빈 땅 채우기**: infill을 class ≤ 3 도로(코스 400m 이내)로 넓힌다. 공원, 숲, 해변, 물, 도로, 기존 건물 위 금지. 추정 건물은 `infill: 1`로 구분. 간선 5~12층, 주택가 3~5층. 예산 초과면 코스와 가까운 곳부터.
16. **보도와 입구**: 지금은 구간 단위 제거라(`BusanSliceGeometry.cs:204`) 입구 하나에 보도가 최대 30m 사라진다. 코스 보도 Sweep을 3m로 세분해 입구 근처만 끊고, class 6 입구는 중앙 펜스와 가로등을 끊지 않는다.
17. **코스 구멍**: s=1685 (7172,5356) lat 4.7을 메운다.
18. **성능**: 지면 평탄화 Python 루프가 느리면 벡터화한다.

### C. 차종

신규 `Editor/BusanSliceVehicles.cs`. 빌드 시 차종별 **구운 프리팹** `GeneratedSlice/TrafficCars/<모델>.prefab` 생성. 소스 prefab과 재질은 건드리지 않는다.

- 굽기: 소스 렌더러를 `root.worldToLocalMatrix * renderer.localToWorldMatrix`로 차체 공간에 변환해 **한 메시**로 합친다(32bit 인덱스). 행렬식 음수면 assert. Hyundai 소스는 비트맵 없이 색 값만 쓰므로(`CREDITS.md`) 재질 색을 정점 색으로 굽는다: `color.rgb` = 재질 `_Color`, `color.a` = 도장 마스크, `uv2` = (smoothness, metallic). 텍스처가 있는 재질은 평균색을 쓰되, 텍스처가 중요한 모델(박스트럭)은 재질별 서브메시를 유지해도 된다.
- 신규 셰이더 `Shaders/CarBaked.shader`(surface Standard, GPU instancing): Albedo = `lerp(vertexColor, _PaintColor, mask)`.
- 유리: 투명 재질은 불투명 어두운 유리 값으로 교체(`rgb 0.03,0.05,0.06`, smoothness 0.92). 렌더 큐 혼재를 없앤다.
- 도장 판별: 같은 모델의 색 변형 prefab 사이에서 **재질이 다른 렌더러가 도장**이다(i30 Black/Blue, Tucson Black/White, Azera Navy/Silver). Azera 창 6개는 이름으로 제외(`ParkingLotAzeraFinish.cs` 참고). Ioniq, Porter는 재질 이름으로 지정.
- 메시 소스와 재질 소스: 형상은 LOD1(Azera 43k, i30 31k, Tucson 18k), 재질 값은 `ReusableVehicles`의 같은 이름 렌더러에서 가져온다. 이름이 대응하지 않으면 보고하고 LOD0(Tucson 33k)로 대체한다. Ioniq 37k, Porter 100k(최대 2대), `Generic_DeliveryTruck` 10k. 번호판은 `ReusableVehicles`에서 가져와 별도 서브메시 1개로 둔다.
- 택시: Azera 흰색 + 지붕 표시등(절차 메시, 주황 발광 + 글자 텍스처). 별도 모델로 취급.
- 도색 재질 7종(`mat-car-*`): 한국 도로 분포에 가깝게 흰 30, 검정 20, 회색 20, 은색 15, 남색 7, 적갈 5, 파랑 3. `RouteTraffic`이 스폰 때 재질을 고른다.
- `LODGroup`을 달아 화면 2% 미만이면 컬링한다(주차, 교통 공통).
- `RouteTraffic`: 가중치 선택, `maxPerPrefab` 3 → 8(Porter 2), 트라이앵글 상한 1.0M 유지. 헤드램프 큐브 제거, 테일램프는 감속 중에만 렌더러 활성.
- 주차 차량: 같은 프리팹. 골목(폭 ≥ 4.6m)과 주택가 도로 가장자리에 추가해 총 70대 이하. 교차로 15m 이내, 코스 위 금지. 합계 트라이앵글과 드로콜을 로그로 남긴다.

### 단계 1 검증

- `py -3 tools/check-unity-compile.py` 0 errors.
- `py -3 tools/check-busan-network.py` **종료 코드 0**: 인위적 막다른 끝 0, 도달 불가 0. 이 스크립트는 생성기를 import하지 않으며 판정 기준을 느슨하게 고치지 않는다.
- `BusanSliceSweep.cs`에 도달성 검사 추가: 코스 부착 도로부터 BFS, 각 도로를 양방향 1m 간격으로 레이캐스트(레이어 30). 중심과 ±0.8m에서 직전 높이와 1.2m 이내(`SurfaceTolerance`)인지 확인한다. 출력 `REACH roads=a/b blocked=...`. 목표 a = b. 틈이 있으면 메시를 메운다.
- 기존 스윕: 코스 holes 0, steps 0, 네트워크 holes 0.
- `drivetest` 추가: 입력 `Evaluate`로 정지 → S 유지 → 0.8초 후 후진 이동 → W → 전진 복귀, 재입력 즉시 전환, Space는 후진 안 됨. 테스트 중 `VehicleInputReceiver`를 비활성화한다. 코스 입구에서 15km/h로 class 6 골목에 들어가 끝까지 주행(온로드 유지).
- 재생: `play 40 <dir> auto shots=4`, `play 25 <dir> auto jump=2217`, `play 25 <dir> auto jump=8741`, 주차 회귀 `play 6 <dir> scene=Assets/_Parkside/Scenes/ParkingPractice.unity`. 로그 오류 0. 게임 뷰 `game-view.png`에 안내 팝업이 없어야 한다.
- 빌드 로그: 정적 트라이앵글, 교통과 주차 트라이앵글, 차 한 대당 렌더러 수.

## 단계 2: 실사감 (D, 단계 1 통과 후)

스크린샷에서 가장 가짜처럼 보인 것부터 고친다. 전후 화면으로 확인한다.

1. **보닛**: 검은 저폴리 판이 화면 아래 25%를 차지한다. i30 도장 렌더러에서 차체 공간 z ≥ 앞유리 밑선의 삼각형만 잘라 실제 보닛 메시와 법선, 도장 재질로 교체한다. 카울, 와이퍼 띠를 어두운 스트립으로 넣는다. 결과가 더 나쁘면 되돌리고 보고한다.
2. **조명과 색**: 그늘이 보라빛이다. ambient 중립화(`sky 0.60,0.64,0.70`, `equator 0.50,0.50,0.49`, `ground 0.30,0.28,0.26` 부근), `saturation` 1.12 → 1.0 부근, fog 시작 150~300m, 끝 5000m, 색은 수평선 하늘. 값은 캡처를 보고 정한다.
3. **도로 재질**: `Shaders/SliceRoad.shader`(world XZ): asphalt 디퓨즈, `clean_asphalt_nor_gl_2k` 노멀, 거시 텍스처 `road_macro.png`(`tools/make-busan-slice-textures.py`에 추가, 96m 이음새 없음: 큰 얼룩, 보수 패치, 긴 균열, 기름 자국). 골목은 낡은 톤의 별도 재질.
4. **보도**: `sidewalk_paving.png` + 노멀(절차 생성: 인터로킹 블록, 블록별 명도 차, 줄눈). 셰이더로 윗면 world XZ 포장, 측면 콘크리트. 코스와 class ≤ 1 보도에 노란 점자블록 띠. 도시 지면 기본색도 평평한 회색에서 벗어나게 한다.
5. **신호등**: 코스 입구 중 class ≤ 2 도로 교차, class ≤ 2 도로끼리의 교차로에 한국형 가로 4구 신호등(지주 + 암 + 등기구). 원통 헬퍼 추가. 녹색 고정, 작동 로직 없음. 코스 쪽 정지선과 횡단보도 추가.
6. **전봇대와 전선**: class 3, 6 도로를 따라 35m 내외 간격 콘크리트 전봇대(테이퍼, 완금, 일부 변압기) + 처짐 있는 전선 3~4가닥. `ParkingLotUtilityNetwork.cs`의 처짐 식과 안티앨리어싱 리본을 참고. 도로 포장 위, 건물 안에 세우지 않는다.
7. **그 외**: 중앙 펜스 색을 무광 검정 → 아연 회색. 데스크톱 한정 MSAA 4x, 그림자 cascade 4(`DriveAssist`가 런타임 적용, `OnDestroy` 복구).

예산: 정적 트라이앵글 1.0M 이하. 초과 시 전선, 전봇대, infill 순으로 줄인다.

캡처: 마린시티 첫 화면, 골목 안 2곳, 교차로 신호등, 광안리, 대교.

## 이번에 안 하는 것 (다음 턴 후보)

버스, 정류장, 방향 표지판, 보행자, 앞유리 안쪽 대시보드, 건물 파사드 다양화, 지붕 설비, 산 지형 질감, AVD 측정. OSM 재수집으로 맵 범위 확장.
