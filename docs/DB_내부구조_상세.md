# PostgreSQL 내부구조 상세

> 현재 구조는 2026-12-13 `0010` [DB 물리 구조](DB_STRUCTURE.md)를 따른다. 아래 내용은 이전 구조·작업의 역사적 기록이다.

> 2026-12-12 이름·영역 변경: [현재 DB 구조](DB_STRUCTURE.md). 아래 내용은 2026-12-01 기준 기록이며 테이블 이름·개수는 당시 기준입니다.

> 최신 구조 SQL·FK·이름 개편 상태: [2026-12-12 DB 구조](db/README.md).
> 아래는 2026-12-01 조사 기록이며 최신 자동예측 4개 테이블과 이후 변경은 상단 링크를 따른다.

2026-12-01 실행 DB 카탈로그 확인 기준이다. SQL은 명령어이며, 여기서 설명하는 실제 DB 프로그램은 PostgreSQL이다.

## 서버 → DB → 스키마 → 테이블 → 행

```text
내 컴퓨터의 Docker Desktop
└─ db-postgres: PostgreSQL 17.7
   └─ solar_believer 데이터베이스
      ├─ public 스키마: 공통 서비스 테이블 32개 + 뷰 1개
      │  ├─ 발전소·위치 정보
      │  ├─ 발전량·시장 수집값
      │  ├─ GFS/JMA 예보와 수집 관리
      │  ├─ 모델·학습·웹 모델 설정
      │  ├─ 예측 실험·입력·결과
      │  ├─ 웹 자산·작업 이력
      │  └─ 기존 VPP·정산·비워 둔 기상청 테이블
      └─ collector_* 스키마 21개: 원천별 수집·호출·수정 이력
         ├─ records: 원천 레코드
         ├─ revisions: 이전 수정본
         ├─ requests: 요청 상태
         ├─ raw_responses: 원본 응답
         └─ calls: 호출 이력 등
```

합계는 기본 테이블 135개와 뷰 1개다. 스키마는 같은 DB 내부의 구분이다.
모든 수집 스키마가 같은 테이블을 갖지는 않는다. 호출 한도 전용 스키마나 예전 기상청 전용 스키마도 있다.
비워 둔 과거 테이블이 남아 있어도 현재 모델이 사용한다는 뜻은 아니다.

## 1. 발전소·위치

| 테이블·뷰 | 주요 항목 | 역할 |
|---|---|---|
| plants | id, name, capacity_kw, latitude, longitude | 등록 발전소 마스터 |
| collector_resource_registry | source, resource, scope_id, name, metadata | 발전사 원천 키·이름·확보 기간 |
| collector_resource_locations | source, resource, scope_id, 위경도, status, provenance | 좌표와 확인 근거 |
| collector_location_sources / collector_resource_location_audits | 근거 원문·해시 / 검토 기록 | 위치 근거와 감사 |
| collector_training_locations | scope_id, 위경도, weather_join_eligible | 학습용 위치 연결을 보여주는 뷰 |

## 2. 발전량과 시장·서비스 예보

`observations`에 여러 출처의 값을 행으로 저장하고 `kind`와 `source`로 구분한다.

| 주요 컬럼 | 뜻 |
|---|---|
| source / record_key | 출처 / 원천 식별 키, 조합 중복 방지 |
| kind | generation, market, weather_forecast 등 자료 종류 |
| scope_id | 발전소·시장·격자 등 자료 대상 |
| observed_at | 발전량 시각 또는 예보 대상 시각 |
| issued_at | 예보 발표 시각 |
| available_at / collected_at | 입수 가능 시각 / 수집 시각 |
| values | 값과 단위·원천 정보가 들어가는 JSON |
| is_demo | 실제 자료와 데모 구별 |

발전량 원천의 단위 검증 전 값은 `generation_raw`로 취급한다. 모두 확정 kWh라고 가정하지 않는다.

## 3. GFS/JMA 기상예보

| 테이블 | 주요 항목 | 역할 |
|---|---|---|
| open_meteo_locations | location_id, 위경도, members | 예보 좌표와 발전소 목록 |
| open_meteo_requests | request_id, model, mode, lead_days, params, body_gzip, sha256 | 원본 요청·응답·수신 근거 |
| open_meteo_hourly | request_id, location_id, model, target_at, variables, units | 시간별 예보 값 |
| open_meteo_tasks | task_id, 날짜 범위, state, attempts, due_at | 수집 대기·재시도 상태 |
| open_meteo_calls / open_meteo_state | 호출시각·비용 / 상태 JSON | 한도 관리·이어받기 |

`model`은 gfs_global/jma_gsm을 구분하며, `mode`는 historical_fixed_lead/live_forecast를 구분한다.
기상청 실측과 GFS/JMA 수치예보는 서로 다른 자료다.

## 4. 학습된 모델과 웹 설정

| 테이블 | 주요 항목 | 역할 |
|---|---|---|
| training_runs | cutoff_at, data_snapshot, metrics, status | 학습 기준·데이터·성능 기록 |
| model_versions | version, training_run_id, artifact_path, sha256, feature_schema, status, active | 모델 버전 장부 |
| model_artifact_blobs | sha256, content, size_bytes, artifact_format, manifest | 실제 모델 파일 바이트 |
| model_analysis_catalog / model_analysis_variants | definition, family, revision | 웹 표시·모델 조합·비중 설정 |

실제 모델 바이너리는 8개이며 현재 candidate/비활성이다. 웹 실험 실행과 운영 승인·활성화는 별도 경로다.

## 5. 예측 요청과 실제 결과

| 테이블 | 주요 항목 | 역할 |
|---|---|---|
| forecast_experiments | id, scope_id, target_date, input_mode, input_snapshot, input_sha256, cutoff_at, status | 실험 요청·동결 입력·진행 상태 |
| forecast_experiment_models | experiment_id, model_id, definition, artifact_sha256, predictions, status | 선택 모델별 정의·시간별 예측 JSON |
| prediction_lab_workers | id, heartbeat_at, job_id | 별도 실행기의 연결 상태 |

하나의 실험에서 여러 모델을 실행할 수 있다. 발전량 실측과 비교 지표는 저장된 예측을 기준으로 조회 시 계산할 수 있다.
기존 `predictions` 테이블은 별도 운영 예측용이다. 현재 0행인 이 테이블만 보고 전체 예측 결과가 없다고 판단하면 안 된다.

## 6. 기타·기존 영역

- `collector_runtime_state`, `collector_migrations`: 수집 상태와 이전 장부.
- `source_dataset_rows`: CSV에서 이전한 자료. 기상청 관측 행만 정리했으며 다른 원천은 보존.
- `job_runs`: 예약/수동 작업 이력.
- `web_assets`: 웹 빌드 파일의 실제 바이트·해시.
- `alembic_version`: DB 구조 버전.
- `vpp_portfolios`, `vpp_memberships`, `vpp_settlements`, `settlements`: 기존 그룹·정산 스키마. 현재 정산 엔진 미구현.
- `weather_forecast_grids`와 과거 기상청 수집 원본: 미사용 자료를 백업 후 비운 상태. 현재 핵심 입력에서 제외.

## 실제 외래키 관계

```mermaid
erDiagram
    open_meteo_requests ||--o{ open_meteo_hourly : request_id
    training_runs o|--o{ model_versions : training_run_id
    forecast_experiments ||--o{ forecast_experiment_models : experiment_id
    model_versions ||--o{ predictions : model_version_id
    predictions ||--o{ settlements : prediction_id
    plants ||--o{ vpp_memberships : plant_id
    vpp_portfolios ||--o{ vpp_memberships : portfolio_id
    vpp_portfolios ||--o{ vpp_settlements : portfolio_id
    model_versions ||--o{ vpp_settlements : model_version_id
```

scope_id·location_id·sha256처럼 이름으로 연결하는 항목은 DB 외래키가 아닌 경우도 있다.
예를 들어 모델 장부와 바이너리는 SHA-256으로 애플리케이션에서 연결하며 위 FK 도식에는 억지로 추가하지 않는다.

전체 목록·근거: [DB 테이블과 보존 범위](DB_테이블과_보존범위.md) · [모델 위치](예측모델_위치와_실행흐름.md) · [기상청 정리 기록](기상청_자료정리_결과.md).
