# 최근 실측 자원 위치 확인 — 2026-11-23

웹/API와 동일한 최근 7일 기준으로 실측이 있는 원천 자원 38개 모두 좌표와 출처를 DB에 기록했다. 최신 실측 대상 시각은 2026-11-22 23:00 KST다. 기존 태양광 31개에 더해 서인천 연료전지 5개 자원과 화성남양 연료전지 2개 자원의 부지 대표점을 추가했다. 단계별 자원 키와 용량 이력을 합치지 않았다.

서인천은 공식 발전본부의 단계별 운영 현황과 공식 지도 좌표를 연결했다. 화성남양은 공식 1·2단계 운영 현황과 OSM에서 운영사가 한국서부발전, 발전 방식이 연료전지로 기록된 공동 부지 도형을 대조했다. 두 부지 모두 단계별 설비 실측점이 아닌 대표점으로 표시한다. 화성남양 OSM의 합계 용량 표기와 공식 용량의 차이는 근거 메모에 남겼으며 용량 검증에는 사용하지 않았다.

연료전지 7개에는 발전원과 `weather_join_eligible=false`를 기록하여 기존 태양광 기상 학습 대상과 구분한다. 38개 전부의 최신 실측 시각·좌표·근거 확인 기록을 `collector_resource_location_audits`에 저장했다. API HTTP 200, 최근 자원 38/38 좌표 및 출처 반환을 확인했다. 상세 목록: `docs/reports/recent_actual_locations_20261123.json`.

---

# 2026-11-23 최신 좌표 반영 결과

이 절이 아래 이전 작업 시점의 집계보다 우선한다. 5개 발전사의 태양광 원천 자원 119개 중 **114개**에 근거가 있는 위치를 연결했다. 공식 좌표 19개, 원본 축 보정 좌표 5개, 부지 대표점 90개다. 대표점은 호기별 패널 실측 위치가 아니며 이 구분과 출처를 유지한다.

| 발전사 | 전체 자원 | 기상 연결 가능 | 후보 | 위치 미확인 |
|---|---:|---:|---:|---:|
| 남동 | 23 | 21 | 2 | 0 |
| 남부 | 32 | 31 | 0 | 1 |
| 중부 | 25 | 24 | 0 | 1 |
| 서부 | 34 | 33 | 0 | 1 |
| 동서 | 5 | 5 | 0 | 0 |

탑선 1/3호기는 장성 공장 부지가 후보이나 개별 호기 대응이 확인되지 않아 `site_candidate`, `weather_join_eligible=false`로 보존한다. 남부 영월철도부지, 중부 괴산중부1호, 서부 고흥 0.995MW는 위치 미확인이다. 이름이 비슷한 발전소 좌표로 대체하지 않았다.

추가 원문과 지오코딩 응답은 `collector_location_sources`에 압축 보존한다. 버전별 `scripts/location_sources/reviewed_location_overrides_*.json`을 순서대로 적용한다. 남동 원등록 좌표와 검토 결과는 `collector_resource_location_audits`에 남긴다. `collector_training_locations` 뷰에서 119개 전체의 위치·확인 수준·기상 연결 가능 여부를 조회할 수 있다.

FastAPI `/api/v1/workspace/plants`에서 좌표, `coordinate_status`, `coordinate_provenance`, `weather_join_eligible`를 확인했다. 서부는 `iwest_generation` 소스의 태양광 자원만 집계한다. 기상 수집 대상은 **114개 자원 / 62개 좌표점**으로 갱신했다. 좌표가 변경된 자원은 이전 기상 위치의 연결을 해제하고 원본 기상 이력은 보존한다. 이는 모델 학습 완료를 뜻하지 않는다.

관련 테스트 22개 통과, API 및 웹 HTTP 200, API·웹·동서 수집기·위치 갱신기·기상 수집기 이미지 빌드 및 재배포를 확인했다. 세부 결과는 `docs/reports/location_review_20261123.json`에 기록했다.

---

# 동서발전 수집과 5개 발전사 좌표 연결

2026-11-23 KST 운영 DB 확인. 운영 체크아웃은 `C:\Users\jgm20\Solar_Believer`이며 OneDrive 체크아웃의 `.env`는 다른 포트를 가리킨다.

## 동서발전

- 출처: https://www.data.go.kr/data/15099650/fileData.do
- Swagger: https://infuser.odcloud.kr/oas/docs?namespace=15099650/v1
- `scripts.collect_ewp`가 Swagger의 게시된 데이터 경로 전체를 페이지 단위로 조회한다. 인증은 헤더로 전달하며 로그/상태/원본 메타데이터에 키를 저장하지 않는다.
- 일별 원본 **7,728행**, 시간별 `public.observations`의 `ewp_solar` **185,472건**, 발전기명 기준 **5개**. 범위 **2022-04-01~2026-06-30**. 파일 기반 과거 스냅샷이며 실시간 발전량이 아니다.
- 원본 응답 gzip, 원본 일별 records, 수정 이력은 PostgreSQL에 보존한다. 동일 값 재수집은 중복을 만들거나 최초 수신시각을 바꾸지 않는다.
- 위도 항목 126.x / 경도 항목 37.x 등 명백한 축 반전만 보정한다. 원본 값은 보존한다. 5개 모두 이 보정에 해당한다.
- 포털은 Wh로 설명하지만 독립 단위 검증 전이므로 `generation_raw`로 보존한다. 임의 kWh 환산·밤 발전량 보정은 하지 않는다.
- `ewp-collector` Compose 서비스는 24시간마다 새 파일 공개 여부를 확인한다. 재시작 정책은 `unless-stopped`이다.

## 좌표와 지도

`scripts.link_plant_locations`는 원천 발전사·자원 키를 그대로 사용한다. 별도 `public.collector_resource_locations`에 좌표/확인 수준/근거를 저장하여 발전량 재수집으로 지워지지 않는다. 근거 원본은 `public.collector_location_sources`에 gzip+SHA256으로 보존한다.

| 발전사 | 수집된 태양광 자원 | 좌표 연결 | 확인 수준 |
|---|---:|---:|---|
| 남동 | 23 | 23 | 공식 허가 좌표 2, 부지 대표점 15, 기존 미검증 6 |
| 남부 | 32 | 30 | 공식 좌표 10, 부지 대표점 20 |
| 중부 | 25 | 22 | 공식 설비 위치 설명 + OSM/KMA 부지 대표점 |
| 서부 | 34 | 16 | 공식 사업소 안내 지도 및 주소 대조 부지 대표점 |
| 동서 | 5 | 5 | 공식 원본 좌표의 축 반전 보정 |

이는 서로 다른 발전사명/용량/호기별 원천 키의 개수다. 전국 실제 발전소 수 또는 중복 제거된 독립 부지 수로 해석하지 않는다. 서부 비태양광 자원은 위 집계에서 제외하지만 기존 원천 데이터와 목록에서는 보존한다.

지도와 발전기 상세에서 공식 좌표 / 보정 좌표 / 부지 대표점 / 기존 미검증 좌표를 구분한다. 위치 미확보 자원은 목록에 남기며 지도에 임의 지점을 만들지 않는다. 같은 부지의 호기들은 같은 대표점에 겹칠 수 있다. 부지 대표점은 호기 위치가 확정된 좌표가 아니다.

- 남부 공식 좌표: https://www.data.go.kr/data/15147894/fileData.do
- 중부 공식 태양광 위치: https://www.komipo.co.kr/kor/content/40/main.do?mnCd=FN021303
- 서부 공식 지도: https://www.iwest.co.kr/sites/iwest/style/js/script.js
- OSM attribution: © OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright
- 남부 위치 API는 현재 인증키로 401이었으나 공개 CSV 다운로드로 확보했다. 추가 API 신청 없이 기존 공식 파일을 이용한다.
- 전국 허가정보 50,000행도 대조용으로 확보했다. 같은 명칭/운영사만으로 연결하지 않았으며 용량 불일치·좌표 누락·다른 설비 가능성은 미확인으로 남겼다.
- 서부 AI친화 주소 자료는 같은 발전기에 상충하는 주소가 반복되어 자동 지오코딩에 사용하지 않았다.

## 실행·검증

```powershell
docker compose build ewp-collector api web
docker compose up -d --no-deps ewp-collector api web
python -m scripts.collect_ewp --once
python -m scripts.link_plant_locations
```

현재 작업 관련 수집/중복 방지/좌표 매칭/조회 테스트 **23 passed** (PostgreSQL 포함), Ruff 통과, 프런트 production build 통과. 확대 실행에서는 기존 예측·VPP 계산 테스트 2개가 실패했으며 이 작업의 완료 검증에 포함해 통과로 표시하지 않는다.

## 2026-11-23 공식 근거 재검토 반영

119개 태양광 원천 자원 중 근거가 연결된 위치 90개(공식 좌표 12, 축 보정 공식 좌표 5, 부지 대표점 73), 기존 미검증 좌표 6개, 좌표 미확인 23개다. 위 표의 남동 연결 23개에는 미검증 6개가 포함된다.

버전별 `scripts/location_sources/reviewed_location_overrides_20261123.json`은 기존 등록 좌표보다 우선한다. 영구 데이터 디렉터리에 이전 파일이 남아도 새 검토를 적용한다. 남동 23개 재검토 문서는 `collector_resource_location_audits`에 수정 전 등록값과 함께 저장한다. API는 `coordinate_status`, `coordinate_source`, `coordinate_provenance`를 반환한다. DB 갱신은 웹의 다음 조회에 반영하며, 자동 위치 갱신 서비스는 5분마다 실행된다.

남동 공식 사업현황 15043277은 주소, 시간별 자료 15167614는 좌표 없는 발전량 자료다. 경상대/두산엔진MG는 전국 태양광 표준자료 15107742의 명칭과 주소를 사업현황과 대조했다. 삼천포/여수는 공식 사업소 안내 지도점, 영흥/영동은 공식 주소와 OSM 사업소 위치를 대조한 대표점이다. 지도점은 호기별 패널 실측값이 아니다.

남동 고흥만·광양항세방·구미·예천·탑선 1/3호기 6개는 기존 좌표 검증을 완료하지 못했다. 특히 탑선 공식 사업현황의 장성 옥상형 사업과 해남의 동명 사업을 구별해야 하므로 두 호기를 장성 본사에 일괄 연결하지 않았다. 중부 서울태양광은 서남물재생센터 소재로 확인했으며 서울화력 좌표를 쓰지 않았다. 서천은 과거 발전소 부지 대표점으로 현재 가동을 의미하지 않는다.

기상 수집 대상 산정에서도 교정 전 좌표가 다시 우선하지 않도록 처리했다. 부지 대표점과 미검증 좌표는 자동으로 신규 기상 격자에 넣지 않는다. 기존 기상 원본은 보존한다.

배포 후 API의 교정 좌표와 전체 근거, DB 감사 문서 23건, 웹/API HTTP 200을 확인했다. 관련 테스트 34개 및 Ruff 통과. 별도 확대 검사에서 기존 전일 예측 계산 테스트가 SQLite/PostgreSQL에서 실패했고, 관련 통과 집계에서는 해당 테스트와 기존 VPP 테스트를 제외했다. 상세 검증 결과는 `docs/reports/location_review_20261123.json`에 기록했다.


## Meteo forecast expansion 2026-11-23

User requested all missing plant locations for forecasts since 2022. Sourced site representative points are now eligible alongside provider coordinates, preserving coordinate status and provenance. Explicit weather_join_eligible=false, site_candidate, and legacy_unverified remain excluded. Applied bundled supplement to operational DB. Active target: 113 resource identities / 61 unique coordinates; old immutable forecasts and location rows retained. Six unresolved identities: koen C003:1, C004:3, K001:1; kospo 997V:1; komipo 8911:001; iwest 고흥태양광|qcap=0.995. Historical queue seeded from 2022-01-01; collector remains running and respects quota.
