# 현재 DB 물리 구조 · 0010

기준: 2026-12-13 KST. 실행 DB `solar_believer`, 코드 `C:/Users/jgm20/Solar_Believer`.
현재 운영 영역은 **128개 기본 테이블·4개 뷰·29개 스키마**다. 테스트용 임시 스키마는 이 집계에서 제외한다.
`public`에는 `alembic_version`만 남긴다. 기상청 전용 스키마·격자 테이블·수집기·조회 경로·기본 키 설정은 제거했다.

## 실제 저장 영역

```mermaid
flowchart TB
    DB[(PostgreSQL · solar_believer)]
    DB --> RAW[출처별 API 원본 스키마 18개]
    RAW --> GENRAW[api_generation_기관_history / live / recovery]
    RAW --> MRAW[api_market_smp_history / live · api_usage]
    DB --> GEN[api_generation · 발전 실측]
    GEN --> MEAS[measurements · 숫자 발전값·원천 단위]
    DB --> MARKET[api_market · 시장]
    MARKET --> PRICE[prices · SMP 숫자 가격]
    DB --> WEATHER[api_weather · GFS와 JMA]
    WEATHER --> WH[api_weather_hourly · 대용량 예보]
    WEATHER --> WF[service_forecasts · 서비스 예보]
    DB --> LOCATION[api_location · 발전소·원천·좌표 마스터]
    DB --> MODELS[models · 학습·모델·파일]
    DB --> FC[forecast · 자동 예측·실험·운영 예측]
    DB --> OPS[ops · 상태·작업·장부·데모]
    DB --> DATA[api_data · 원본 CSV와 통합 조회 뷰]
    DB --> REST[settlement · 정산 / web · 웹 자산]
```

출처별 원본 스키마는 원본 응답·호출·수정·이어받기 이력을 보존한다. 실제 시간별 서비스 값은 아래 독립 테이블에 저장한다.

| 실제 저장 테이블 | 적용 후 확인 건수 | 주요 값·역할 |
|---|---:|---|
| `api_generation.measurements` | 4,121,736 | 발전 실측. 숫자 `raw_value`, 원천 단위 `value_unit`, 시각·발전소·출처 |
| `api_market.prices` | 86,784 | SMP. 숫자 `price_krw_kwh`, 시장 범위와 시각 |
| `api_weather.service_forecasts` | 159,168 | 서비스 예보. 원본 요청과 `request_id` FK 연결 |
| `ops.demo_observations` | 3 | 실제 자료와 분리한 데모 값 |

건수는 확인 시점 값이며 수집으로 증가할 수 있다. 이전 공통 테이블의 **4,367,691행**은 종류별 행 수·ID 합계·원본 내용 체크섬을 비교해 동일함을 확인했다.

`api_data.api_observations`는 위 네 테이블을 `UNION ALL`로 읽는 **조회 전용 뷰**다. 저장 테이블이 아니다. 기존 웹·학습 조회를 유지하기 위한 계약이며, 수집과 작업 저장은 종류별 실제 테이블로 직접 보낸다.

발전량의 기존 JSON 원문은 그대로 보존한다. 단위가 확인되지 않은 값을 임의로 kWh로 바꾸지 않고 `value_unit=unverified`로 둔다. 동서발전의 확인된 Wh 원천도 원천 단위를 보존한다. 기존 웹 표시 변환은 별도 계약을 따른다.

## 발전소·원천 식별 관계

| 테이블·뷰 | 역할 |
|---|---|
| `api_location.providers` | API 출처 키·서비스 출처 키·자료 종류. 8개 |
| `api_location.assets` | 공통 발전소/자원 식별자 `scope_id`. 137개 |
| `api_location.api_resources` | API 원천 자원과 공통 식별자 연결. 137개 |
| `api_location.api_plants` | 용량·위경도·시장 지역이 등록된 발전소 정보 |
| `api_location.api_location_points` | 원천별 검토 좌표·정확도·근거 |
| `api_location.api_location_audits/sources` | 좌표 검토와 근거 원문 |
| `api_location.weather_members` | 예보 지점과 기존 자원의 연결을 읽는 관계 뷰. 114개 연결 |
| `api_location.api_location_training` | 자원과 검토 위치의 학습용 뷰 |

`api_resources`의 `(service_source,scope_id)`는 UNIQUE다. 발전 실측과 자동 예측 출력은 **출처와 발전소를 묶어서** 참조한다. 존재하는 발전소라도 다른 기관의 데이터로 잘못 연결하면 FK가 막는다.
원천 자원·발전소 등록 시 공통 식별자를 같은 트랜잭션에서 등록한다. 수집 중 새 자원이 생겨도 FK를 우회하지 않는다.

```mermaid
erDiagram
    providers ||--o{ api_resources : api_source
    assets ||--o{ api_resources : scope_id
    assets ||--o| api_plants : id
    api_resources ||--o{ measurements : "service_source + scope_id"
    providers ||--o{ measurements : "service_source + kind"
    providers ||--o{ prices : "service_source + kind"
    api_resources ||--o{ api_location_points : "source + resource"
    api_weather_requests ||--o{ api_weather_hourly : request_id
    api_weather_requests o|--o{ service_forecasts : request_id
    api_resources ||--o{ forecast_auto_outputs : "service_source + scope_id"
    model_training_runs o|--o{ model_versions : training_run_id
    model_versions ||--o{ forecast_auto_runs : "version + sha256"
    forecast_auto_inputs ||--o{ forecast_auto_runs : input_sha256
    forecast_auto_runs ||--o{ forecast_auto_outputs : run_id
    forecast_lab_runs ||--o{ forecast_lab_models : experiment_id
```

위 선은 실제 외래키 중 주요 관계다. 전체 FK는 **23개**다.
`weather_members`는 JSON 원본 연결을 기존 자원과 조인하는 뷰이며 독립 저장 테이블이나 FK가 아니다. 모델 파일 바이트와 모델 장부 SHA 연결 중 애플리케이션에서 검사하는 부분도 있으므로 모두 FK라고 해석하지 않는다.

## 모델·예측·운영 영역

| 스키마 | 테이블·역할 |
|---|---|
| `models` | `model_training_runs`, `model_versions`, `model_artifact_blobs`, `model_analysis_catalog`, `model_analysis_variants` |
| `forecast` | `forecast_auto_inputs/runs/outputs/workers`, `forecast_lab_runs/models/workers`, `predictions` |
| `ops` | `ops_job_runs`, `ops_collector_state`, `ops_ingestion_history`, `ops_database_catalog` 뷰, `demo_observations` |
| `settlement` | `settlements`, `vpp_portfolios`, `vpp_memberships`, `vpp_settlements` |
| `web` | `web_assets` |
| `api_data` | `api_dataset_rows`, `api_observations` 조회 뷰 |
| `public` | `alembic_version` |

자동 예측 실행의 모델 ID·SHA-256은 모델 버전 장부의 동일 조합을 FK로 참조한다. 기존 실행 이력을 다른 바이너리로 조용히 바꾸는 일을 차단한다.
ESS 확률분포와 SDP 결과는 현재 요청 시 계산하며 별도 DB 테이블에는 저장하지 않는다. 예측·실측은 DB에서 읽는다.

## 조회 예시

```sql
SELECT a.name,m.observed_at,m.raw_value,m.value_unit
FROM api_generation.measurements m
JOIN api_location.assets a USING(scope_id)
WHERE m.source='kospo_solar'
ORDER BY m.observed_at DESC LIMIT 30;

SELECT schema_name,relation_name,domain,estimated_rows,pg_size_pretty(total_bytes)
FROM ops.ops_database_catalog
ORDER BY schema_name,relation_name;
```

DB 기본 검색 경로에 실제 영역을 등록해 기존의 스키마 생략 조회도 유지한다. 쓰기는 `fact_table(kind)` 계약으로 실제 저장 테이블을 선택한다. 통합 뷰에 `INSERT ... ON CONFLICT`를 보내지 않는다.
SQLAlchemy 모델은 API 조회 계약이며, Alembic 자동 생성은 실제 영역의 메타데이터를 사용한다. 조회 뷰를 저장 테이블로 다시 만들거나 ORM에 없는 원본/사실 테이블을 자동 삭제하지 않도록 제한했다.

## 적용·검증·점검

- `0009`: 기상청 전용 구조와 관련 장부 제거. 과거 테스트에 남은 별도 잔재도 정리했다.
- `0010`: 실제 스키마 이동, 데이터 종류별 저장 분리, 숫자 파생 컬럼과 원천·발전소·모델 FK 도입.
- 원본 내용 체크섬 보존, 기본 테이블·FK 상태, 실제 쓰기·조회·되돌리기를 검증했다. 상세 근거는 [적용 결과](DB_RESTRUCTURE_20261213.md), [JSON 기록](reports/db_restructure_20261213.json).
- 현재 구조 전용 덤프와 카탈로그는 [db/](db/)의 `20261213` 파일을 따른다. 이전 날짜 파일은 당시 구조의 기록이다.
- `python -m scripts.db_explorer`: `http://127.0.0.1:8765` 읽기 전용 탐색기. DB 카탈로그를 직접 읽으며 과거 정적 목록을 현재 구조처럼 표시하지 않는다.
- 작업 폴더의 `db-inspection/actual-schema.sql`, `catalog.json`, `schema-report.html`도 새 구조로 갱신했다.
