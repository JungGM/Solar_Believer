# DB 영역과 이름 규칙

기준: 2026-12-12 KST. 실행 원본은 `C:/Users/jgm20/Solar_Believer`이며 Alembic `0008`에서 적용하는 구조다.
하나의 PostgreSQL을 유지한다. 수집 원본은 출처별 `api_*` 스키마, 공통 가공 데이터와 서비스 데이터는 `public` 안의 영역별 접두어로 구분한다.

## 영역별 구성

| 영역 | 스키마·테이블 | 역할 |
|---|---|---|
| 발전량 API 원본 | `api_generation_{기관}_{구분}.records/requests/revisions/raw_responses/calls` | koen·kospo·komipo·iwest·ewp, 과거·실시간·복구 원본과 이력 |
| 시장 API 원본 | `api_market_smp_history`, `api_market_smp_live` | SMP 수집 원본 |
| 기상청 API 원본 | `api_weather_kma_history/live/hub` | 기존 기상청 원본·큐·구조 보존 |
| 공통 API 값 | `api_observations`, `api_dataset_rows` | 발전량·시장·기상 서비스 값과 CSV 이전 자료 |
| 예보 API | `api_weather_hourly/requests/locations/tasks/calls/state`, `api_weather_kma_grids` | Open-Meteo 경유 GFS/JMA 예보, 원문, 수집 큐와 한도 |
| 발전소·위치 API 영역 | `api_plants`, `api_resources`, `api_location_points/audits/sources/training` | 발전소 마스터, 원천 자원, 좌표·출처·검토 근거와 학습 위치 뷰 |
| 모델 | `model_training_runs`, `model_versions`, `model_artifact_blobs`, `model_analysis_*` | 학습·모델 파일·버전·웹 모델 설정 |
| 자동 예측 | `forecast_auto_inputs/runs/outputs/workers` | 입력 동결, 실행, 발전소별 출력, heartbeat |
| 예측 실험 | `forecast_lab_runs/models/workers` | 수동 실험과 모델별 결과 |
| 기존 운영·정산 | `predictions`, `settlements`, `vpp_*` | 기존 운영 예측과 VPP·정산 구조 보존 |
| 운영 | `ops_job_runs`, `ops_collector_state`, `ops_ingestion_history`, `ops_database_catalog` | 작업·이어받기·이전 이력·영역별 구조 조회 |
| 웹·스키마 버전 | `web_assets`, `alembic_version` | 웹 자산과 마이그레이션 버전 |

`api_location_*`에는 API 좌표뿐 아니라 기존의 검토·대표점·출처 자료도 포함된다. 이름 변경으로 좌표의 정확도나 근거를 새로 확정하지 않는다.
GFS/JMA는 `model` 컬럼으로 구분하며 같은 시간축·원문 요청 계약을 공유하므로 두 개의 대형 테이블로 복사하지 않는다.
`history/live/recovery/repair_20261127`은 서로 다른 적재 경로와 이력을 보존하는 구분이다. 같은 기관이라는 이유로 합치면 원본 키가 충돌할 수 있어 분리한다.

## 데이터 흐름과 실제 외래키

```mermaid
flowchart LR
    raw[api_generation_* / api_market_* 원본] --> values[api_observations]
    loc[api_resources / api_location_*] --> weather[api_weather_*]
    values --> train[model_training_runs / model_versions]
    weather --> train
    train --> auto[forecast_auto_*]
    train --> lab[forecast_lab_*]
    weather --> auto
    auto --> ess[연속 실측 통과 발전소의 ESS 시뮬레이션]
    values --> ess
```

위 도표는 처리 흐름이다. 실제 외래키는 아래 관계이며 `scope_id`, 모델 SHA-256 등 애플리케이션에서 연결하는 값과 구분한다.

```mermaid
erDiagram
    model_training_runs o|--o{ model_versions : training_run_id
    model_versions ||--o{ predictions : model_version_id
    predictions ||--o{ settlements : prediction_id
    api_weather_requests ||--o{ api_weather_hourly : request_id
    forecast_lab_runs ||--o{ forecast_lab_models : experiment_id
    forecast_auto_inputs ||--o{ forecast_auto_runs : input_sha256
    forecast_auto_runs ||--o{ forecast_auto_outputs : run_id
    api_plants ||--o{ vpp_memberships : plant_id
    vpp_portfolios ||--o{ vpp_memberships : portfolio_id
    vpp_portfolios ||--o{ vpp_settlements : portfolio_id
    model_versions ||--o{ vpp_settlements : model_version_id
```

## 이전 이름 → 현재 이름

| 이전 public 테이블·뷰 | 현재 이름 |
|---|---|
| `observations` | `api_observations` |
| `plants` | `api_plants` |
| `collector_resource_registry` | `api_resources` |
| `collector_resource_locations` | `api_location_points` |
| `collector_resource_location_audits` | `api_location_audits` |
| `collector_location_sources` | `api_location_sources` |
| `collector_training_locations` | `api_location_training` |
| `collector_runtime_state` | `ops_collector_state` |
| `collector_migrations` | `ops_ingestion_history` |
| `source_dataset_rows` | `api_dataset_rows` |
| `weather_forecast_grids` | `api_weather_kma_grids` |
| `open_meteo_hourly` | `api_weather_hourly` |
| `open_meteo_locations` | `api_weather_locations` |
| `open_meteo_requests` | `api_weather_requests` |
| `open_meteo_tasks` | `api_weather_tasks` |
| `open_meteo_calls` | `api_weather_calls` |
| `open_meteo_state` | `api_weather_state` |
| `training_runs` | `model_training_runs` |
| `job_runs` | `ops_job_runs` |
| `auto_forecast_inputs` | `forecast_auto_inputs` |
| `auto_forecast_runs` | `forecast_auto_runs` |
| `auto_forecast_outputs` | `forecast_auto_outputs` |
| `auto_forecast_workers` | `forecast_auto_workers` |
| `forecast_experiments` | `forecast_lab_runs` |
| `forecast_experiment_models` | `forecast_lab_models` |
| `prediction_lab_workers` | `forecast_lab_workers` |

### 수집 원본 스키마 대응표

| 이전 스키마 | 현재 스키마 |
|---|---|
| `collector_dda31b4676408df87828` | `api_generation_koen_history` |
| `collector_fd26c812fa42f9062b85` | `api_generation_koen_live` |
| `collector_78f68a7c174d4c3024a9` | `api_generation_kospo_history` |
| `collector_a816e31de3878372bd19` | `api_generation_kospo_live` |
| `collector_a5071eac0b210936e0d1` | `api_generation_komipo_history` |
| `collector_c5cf40e1cb825a71101d` | `api_generation_komipo_live` |
| `collector_ef65b7002b17f3f40fab` | `api_generation_iwest_history` |
| `collector_1fa5ade7e050aa5f97d2` | `api_generation_iwest_live` |
| `collector_1594a67251fd9813f9de` | `api_market_smp_history` |
| `collector_94265ecb81fe2ae0754d` | `api_market_smp_live` |
| `collector_0608af7ee96d11834a6c` | `api_weather_kma_history` |
| `collector_5335406269cf3a3964d1` | `api_weather_kma_live` |
| `collector_7c22670c007270acdbe1` | `api_generation_ewp_live` |
| `collector_175a84630353eff8e8a7` | `api_generation_iwest_recovery` |
| `collector_6c0d95519e1c85c1b672` | `api_generation_komipo_recovery` |
| `collector_2f911a0c315566f5ec78` | `api_generation_koen_repair_20261127` |
| `collector_388fc859035b79f1b386` | `api_generation_kospo_repair_20261127` |
| `collector_b1ed7a4606ab60d0eef2` | `api_generation_komipo_repair_20261127` |
| `collector_fe44e34a2b484db5ff1e` | `api_generation_iwest_repair_20261127` |
| `collector_ae283100f9caac1589e5` | `api_usage` |
| `collector_f4866e64c967937a22ed` | `api_weather_kma_hub` |

수집 디렉터리와 새 스키마의 대응은 `scripts/db_layout.py`에서 관리한다. 알려진 경로는 호스트와 Docker에서 같은 이름을 사용한다.
사용자가 새로 지정한 경로는 `api_custom_{경로이름}_{해시}`로 분리하며, 테스트는 `tcol_*`만 사용한다.

## 적용·되돌리기

1. 새 이미지와 코드를 먼저 준비하고, 웹 API·수집기·스케줄러·호스트 예측 실행기를 멈춘다.
2. 현재 스키마 덤프와 객체 OID·저장 파일 식별자, 기존 외래키 정의를 기록한다.
3. `.venv/Scripts/python.exe -m alembic -c backend/alembic.ini upgrade head`를 실행한다.
4. 동일 객체·저장 파일·외래키가 유지되는지 확인하고 새 코드로 서비스를 재시작한다.
5. 웹 준비 상태와 ESS 목록·직접 조회·시뮬레이션 차단을 확인한다.

`0008`은 `ALTER SCHEMA/TABLE/VIEW ... RENAME`을 사용한다. 대형 테이블을 복사하거나 기존 발전량·예보·모델·예측 결과를 삭제하지 않는다.
이전 장부 안의 namespace 값도 함께 바꿔 이미 완료한 적재를 새 작업으로 오인하지 않게 한다. 기존 인덱스·제약·시퀀스 이름은 유지한다.
구조 이름이 충돌하면 트랜잭션 전체를 실패시키며, 잠금 획득은 8초로 제한한다.

되돌릴 때는 같은 실행기를 멈추고 `alembic -c backend/alembic.ini downgrade 0007`을 실행한 뒤 구버전 코드를 함께 복구한다.
새 이름을 사용하는 코드와 구버전 DB를 섞어 실행하지 않는다. 스키마 덤프는 구조 백업이며 행 데이터 전체 백업이 아니다.

```sql
-- 영역별 실제 구조와 대략적인 행 수, 인덱스·TOAST를 포함한 저장 크기
SELECT domain, schema_name, relation_name, relation_type,
       estimated_rows, pg_size_pretty(total_bytes) AS total_size
FROM public.ops_database_catalog
ORDER BY domain, schema_name, relation_name;
```

`estimated_rows`는 PostgreSQL 통계 추정치이며 정확한 행 수가 아니다.
새 스냅샷은 [db/](db/), 적용·검증 결과는 [DB_REFACTOR_VALIDATION.md](DB_REFACTOR_VALIDATION.md)를 참고한다.

## ESS 적용 대상

과거에 예측 결과가 저장됐다는 이유만으로 ESS 목록에 넣지 않는다.
최근 완료일 기준 7일 연속으로 매일 24개 유효한 시간별 실측과 매일 양수 발전이 있어야 하고, 마지막 유효 실측은 48시간 이내여야 한다.
자료 공개 지연을 고려해 기준 완료일은 어제 또는 그제만 허용한다. 오늘의 일부 실측으로 빠진 완료일을 대체하지 않는다.
원천별로 최신 수정본을 사용하며 결측·음수·비유한 값·중복 시간은 유효 시간을 늘리지 않는다. 품질 이상·보류, 운영 중지, 등록 원천 불일치도 제외한다.
이 기준은 발전소 목록, 예측 상세 조회, 저장 예측 기반 ESS 시뮬레이션에서 동일하게 검사한다. 데이터가 부족하면 대상을 늘려 채우지 않는다.
