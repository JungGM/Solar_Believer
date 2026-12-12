# DB 테이블과 보존 범위

> 현재 구조는 2026-12-13 `0010` [DB 물리 구조](DB_STRUCTURE.md)를 따른다. 아래 내용은 이전 구조·작업의 역사적 기록이다.

> 2026-12-12 이름·영역 변경: [현재 DB 구조](DB_STRUCTURE.md). 아래 내용은 2026-12-01 기준 기록이며 테이블 이름·개수는 당시 기준입니다.

> 최신 실행 카탈로그와 0008 이름 대응표는 [2026-12-12 DB 구조](db/README.md)를 따른다.
> 아래 135개 표는 이전 시점의 보존 기록이다. 최신 조회는 139개다.

기준: 2026-12-01. 실제 `solar_believer` 카탈로그에서 확인한 **135개 기본 테이블 + 1개 뷰**다.
`public`과 수집 전용 `collector_*` 스키마 21개를 같은 PostgreSQL DB 안에서 사용한다.
스키마는 DB 내부의 폴더 같은 구분이며 서로 다른 외부 서버를 뜻하지 않는다.

## 용도별 구분

| 분류 | 실제 테이블 | 역할·보존 정책 |
|---|---|---|
| 발전량·시장·예보 서비스 값 | `observations` | kind/source/scope_id/시각/values JSON으로 구분. 발전량·GFS/JMA·SMP 보존; 미사용 KMA 행만 정리 |
| 발전소 원천 자원 | `collector_resource_registry` | 원천 키·이름·확보 기간·메타데이터, 보존 |
| 위치와 근거 | `collector_resource_locations`, `collector_resource_location_audits`, `collector_location_sources` | 좌표·검토·위치 근거 원문, 보존 |
| 학습용 위치 뷰 | `collector_training_locations` | 기본 테이블이 아닌 뷰. 자원/좌표 연결 |
| GFS/JMA 예보 | `open_meteo_hourly`, `open_meteo_locations`, `open_meteo_requests` | 시간별 예보·좌표·원본 요청, 보존 |
| GFS/JMA 수집 관리 | `open_meteo_tasks`, `open_meteo_calls`, `open_meteo_state` | 큐·호출 한도·이어받기, 보존 |
| CSV 이전 자료 | `source_dataset_rows` | dataset/row_number/payload. KMA 관측 CSV 행만 정리, 발전량·메타·허가 등 다른 자료 보존 |
| 수집 상태·이전 장부 | `collector_runtime_state`, `collector_migrations` | JSON 상태·적재 이력. 과거 적재 건수는 현재 잔존 행 수와 다를 수 있음 |
| 원천 수집 스키마 | `collector_*/records,revisions,requests,raw_responses,calls` 등 | 출처별 원본·수정·호출 이력. 공용 이력 보존 |
| 기상청 과거 예보 | `weather_forecast_grids` | 기상청 격자 원문. 현재 모델 미사용으로 백업 후 해당 KMA 행만 정리 |
| 기상청 과거 관측/원본 | `collector_f4866e64c967937a22ed.observations,raw_responses` | 현재 모델 미사용으로 백업 후 내용 정리. tasks/calls/settings 장부와 테이블 구조는 보존 |
| 실제 모델 파일 바이트 | `model_artifact_blobs` | SHA-256별 BYTEA·manifest, 모델 8개 보존 |
| 모델 장부·학습 | `model_versions`, `training_runs` | 모델 버전·상태·피처·학습 이력, 보존 |
| 웹 모델 설정 | `model_analysis_catalog`, `model_analysis_variants` | 표시·전문가 비중·설정 revision, 보존 |
| 실제 웹 예측 실험 | `forecast_experiments`, `forecast_experiment_models`, `prediction_lab_workers` | 큐·입력 스냅샷·시간별 예측 JSON·실행기 heartbeat, 보존 |
| 기존 운영 예측·정산 | `predictions`, `settlements` | 구조 존재, 점검 시 0행. 자동 적재/계산 미구현 |
| 발전소 마스터 | `plants` | 28행. 원천 자원 장부와 역할이 다르므로 같은 건수라고 가정하지 않음 |
| 기존 VPP | `vpp_portfolios`, `vpp_memberships`, `vpp_settlements` | 기존 코드와 스키마 보존. 현재 핵심 예측 구성도에서 분리 |
| 작업 이력 | `job_runs` | 예약/수동 작업 결과. skipped를 모델 실행 성공으로 해석하지 않음 |
| 웹 파일 | `web_assets` | 배포용 빌드 자산의 바이트·해시 |
| 스키마 버전 | `alembic_version` | 점검 시 `0006`; migration 적용은 이번에 실행하지 않음 |

## 주요 관계

```mermaid
erDiagram
    training_runs o|--o{ model_versions : training_run_id
    model_versions ||--o{ predictions : model_version_id
    predictions ||--o{ settlements : prediction_id
    forecast_experiments ||--o{ forecast_experiment_models : experiment_id
    open_meteo_requests ||--o{ open_meteo_hourly : request_id
    plants ||--o{ vpp_memberships : plant_id
    vpp_portfolios ||--o{ vpp_memberships : portfolio_id
    vpp_portfolios ||--o{ vpp_settlements : portfolio_id
    model_versions ||--o{ vpp_settlements : model_version_id
```

`scope_id`라는 같은 이름만으로 FK가 성립하지 않는다. `model_versions.sha256`과 `model_artifact_blobs.sha256`은 애플리케이션에서 연결하며 DB FK와 구별한다.
전체 실제 FK 정의는 아래 목록과 근거 JSON을 따른다.

## 정리 전 확인 건수

이 표는 삭제 전 스냅샷이며 삭제 후 잔존 건수가 아니다. 수집 프로세스가 계속 갱신하는 자료의 건수는 변한다.

| 대상 | 건수 |
|---|---:|
| `model_versions` | 8 |
| `model_artifact_blobs` | 8 |
| `predictions` | 0 |
| `settlements` | 0 |
| `training_runs` | 5 |
| `plants` | 28 |
| `vpp_portfolios` | 0 |
| `forecast_experiments` | 5 |
| `forecast_experiment_models` | 28 |
| `kma_observations` | 873 |

### 서비스 수집값: 삭제 전

| kind | source | demo | 행 수 |
|---|---|---|---:|
| generation | demo | True | 1 |
| generation | ewp_solar | False | 185,472 |
| generation | iwest_generation | False | 1,462,872 |
| generation | koen_solar | False | 958,248 |
| generation | komipo_solar | False | 384,072 |
| generation | kospo_solar | False | 611,232 |
| market | demo | True | 1 |
| market | kpx_smp | False | 86,184 |
| weather_forecast | kma_vilage_forecast | False | 393,601 |
| weather_forecast | open_meteo_gfs_global | False | 6,648 |
| weather_forecast | open_meteo_jma_gsm | False | 26,040 |
| weather_observation | demo | True | 1 |

### GFS/JMA: 보존 대상

| 모델 | 입력 구분 | 행 수 |
|---|---|---:|
| gfs_global | historical_fixed_lead | 6,064,632 |
| gfs_global | live_forecast | 6,648 |
| jma_gsm | historical_fixed_lead | 6,671,112 |
| jma_gsm | live_forecast | 26,040 |

## 전체 실제 테이블·뷰 목록

이름에 observations가 있어도 public 서비스 값과 개별 수집기의 원본은 다른 테이블이다. 빈 테이블이나 과거 스키마도 임의 삭제하지 않는다.

| 스키마 | 테이블·뷰 | 구분 |
|---|---|---|
| `collector_0608af7ee96d11834a6c` | `calls` | BASE TABLE |
| `collector_0608af7ee96d11834a6c` | `raw_responses` | BASE TABLE |
| `collector_0608af7ee96d11834a6c` | `records` | BASE TABLE |
| `collector_0608af7ee96d11834a6c` | `requests` | BASE TABLE |
| `collector_0608af7ee96d11834a6c` | `revisions` | BASE TABLE |
| `collector_1594a67251fd9813f9de` | `calls` | BASE TABLE |
| `collector_1594a67251fd9813f9de` | `raw_responses` | BASE TABLE |
| `collector_1594a67251fd9813f9de` | `records` | BASE TABLE |
| `collector_1594a67251fd9813f9de` | `requests` | BASE TABLE |
| `collector_1594a67251fd9813f9de` | `revisions` | BASE TABLE |
| `collector_175a84630353eff8e8a7` | `calls` | BASE TABLE |
| `collector_175a84630353eff8e8a7` | `raw_responses` | BASE TABLE |
| `collector_175a84630353eff8e8a7` | `records` | BASE TABLE |
| `collector_175a84630353eff8e8a7` | `requests` | BASE TABLE |
| `collector_175a84630353eff8e8a7` | `revisions` | BASE TABLE |
| `collector_1fa5ade7e050aa5f97d2` | `calls` | BASE TABLE |
| `collector_1fa5ade7e050aa5f97d2` | `raw_responses` | BASE TABLE |
| `collector_1fa5ade7e050aa5f97d2` | `records` | BASE TABLE |
| `collector_1fa5ade7e050aa5f97d2` | `requests` | BASE TABLE |
| `collector_1fa5ade7e050aa5f97d2` | `revisions` | BASE TABLE |
| `collector_2f911a0c315566f5ec78` | `calls` | BASE TABLE |
| `collector_2f911a0c315566f5ec78` | `raw_responses` | BASE TABLE |
| `collector_2f911a0c315566f5ec78` | `records` | BASE TABLE |
| `collector_2f911a0c315566f5ec78` | `requests` | BASE TABLE |
| `collector_2f911a0c315566f5ec78` | `revisions` | BASE TABLE |
| `collector_388fc859035b79f1b386` | `calls` | BASE TABLE |
| `collector_388fc859035b79f1b386` | `raw_responses` | BASE TABLE |
| `collector_388fc859035b79f1b386` | `records` | BASE TABLE |
| `collector_388fc859035b79f1b386` | `requests` | BASE TABLE |
| `collector_388fc859035b79f1b386` | `revisions` | BASE TABLE |
| `collector_5335406269cf3a3964d1` | `calls` | BASE TABLE |
| `collector_5335406269cf3a3964d1` | `raw_responses` | BASE TABLE |
| `collector_5335406269cf3a3964d1` | `records` | BASE TABLE |
| `collector_5335406269cf3a3964d1` | `requests` | BASE TABLE |
| `collector_5335406269cf3a3964d1` | `revisions` | BASE TABLE |
| `collector_6c0d95519e1c85c1b672` | `calls` | BASE TABLE |
| `collector_6c0d95519e1c85c1b672` | `raw_responses` | BASE TABLE |
| `collector_6c0d95519e1c85c1b672` | `records` | BASE TABLE |
| `collector_6c0d95519e1c85c1b672` | `requests` | BASE TABLE |
| `collector_6c0d95519e1c85c1b672` | `revisions` | BASE TABLE |
| `collector_78f68a7c174d4c3024a9` | `calls` | BASE TABLE |
| `collector_78f68a7c174d4c3024a9` | `raw_responses` | BASE TABLE |
| `collector_78f68a7c174d4c3024a9` | `records` | BASE TABLE |
| `collector_78f68a7c174d4c3024a9` | `requests` | BASE TABLE |
| `collector_78f68a7c174d4c3024a9` | `revisions` | BASE TABLE |
| `collector_7c22670c007270acdbe1` | `calls` | BASE TABLE |
| `collector_7c22670c007270acdbe1` | `raw_responses` | BASE TABLE |
| `collector_7c22670c007270acdbe1` | `records` | BASE TABLE |
| `collector_7c22670c007270acdbe1` | `requests` | BASE TABLE |
| `collector_7c22670c007270acdbe1` | `revisions` | BASE TABLE |
| `collector_94265ecb81fe2ae0754d` | `calls` | BASE TABLE |
| `collector_94265ecb81fe2ae0754d` | `raw_responses` | BASE TABLE |
| `collector_94265ecb81fe2ae0754d` | `records` | BASE TABLE |
| `collector_94265ecb81fe2ae0754d` | `requests` | BASE TABLE |
| `collector_94265ecb81fe2ae0754d` | `revisions` | BASE TABLE |
| `collector_a5071eac0b210936e0d1` | `calls` | BASE TABLE |
| `collector_a5071eac0b210936e0d1` | `raw_responses` | BASE TABLE |
| `collector_a5071eac0b210936e0d1` | `records` | BASE TABLE |
| `collector_a5071eac0b210936e0d1` | `requests` | BASE TABLE |
| `collector_a5071eac0b210936e0d1` | `revisions` | BASE TABLE |
| `collector_a816e31de3878372bd19` | `calls` | BASE TABLE |
| `collector_a816e31de3878372bd19` | `raw_responses` | BASE TABLE |
| `collector_a816e31de3878372bd19` | `records` | BASE TABLE |
| `collector_a816e31de3878372bd19` | `requests` | BASE TABLE |
| `collector_a816e31de3878372bd19` | `revisions` | BASE TABLE |
| `collector_ae283100f9caac1589e5` | `blocks` | BASE TABLE |
| `collector_ae283100f9caac1589e5` | `calls` | BASE TABLE |
| `collector_ae283100f9caac1589e5` | `raw_responses` | BASE TABLE |
| `collector_b1ed7a4606ab60d0eef2` | `calls` | BASE TABLE |
| `collector_b1ed7a4606ab60d0eef2` | `raw_responses` | BASE TABLE |
| `collector_b1ed7a4606ab60d0eef2` | `records` | BASE TABLE |
| `collector_b1ed7a4606ab60d0eef2` | `requests` | BASE TABLE |
| `collector_b1ed7a4606ab60d0eef2` | `revisions` | BASE TABLE |
| `collector_c5cf40e1cb825a71101d` | `calls` | BASE TABLE |
| `collector_c5cf40e1cb825a71101d` | `raw_responses` | BASE TABLE |
| `collector_c5cf40e1cb825a71101d` | `records` | BASE TABLE |
| `collector_c5cf40e1cb825a71101d` | `requests` | BASE TABLE |
| `collector_c5cf40e1cb825a71101d` | `revisions` | BASE TABLE |
| `collector_dda31b4676408df87828` | `calls` | BASE TABLE |
| `collector_dda31b4676408df87828` | `raw_responses` | BASE TABLE |
| `collector_dda31b4676408df87828` | `records` | BASE TABLE |
| `collector_dda31b4676408df87828` | `requests` | BASE TABLE |
| `collector_dda31b4676408df87828` | `revisions` | BASE TABLE |
| `collector_ef65b7002b17f3f40fab` | `calls` | BASE TABLE |
| `collector_ef65b7002b17f3f40fab` | `raw_responses` | BASE TABLE |
| `collector_ef65b7002b17f3f40fab` | `records` | BASE TABLE |
| `collector_ef65b7002b17f3f40fab` | `requests` | BASE TABLE |
| `collector_ef65b7002b17f3f40fab` | `revisions` | BASE TABLE |
| `collector_f4866e64c967937a22ed` | `calls` | BASE TABLE |
| `collector_f4866e64c967937a22ed` | `observations` | BASE TABLE |
| `collector_f4866e64c967937a22ed` | `raw_responses` | BASE TABLE |
| `collector_f4866e64c967937a22ed` | `settings` | BASE TABLE |
| `collector_f4866e64c967937a22ed` | `tasks` | BASE TABLE |
| `collector_fd26c812fa42f9062b85` | `calls` | BASE TABLE |
| `collector_fd26c812fa42f9062b85` | `raw_responses` | BASE TABLE |
| `collector_fd26c812fa42f9062b85` | `records` | BASE TABLE |
| `collector_fd26c812fa42f9062b85` | `requests` | BASE TABLE |
| `collector_fd26c812fa42f9062b85` | `revisions` | BASE TABLE |
| `collector_fe44e34a2b484db5ff1e` | `calls` | BASE TABLE |
| `collector_fe44e34a2b484db5ff1e` | `raw_responses` | BASE TABLE |
| `collector_fe44e34a2b484db5ff1e` | `records` | BASE TABLE |
| `collector_fe44e34a2b484db5ff1e` | `requests` | BASE TABLE |
| `collector_fe44e34a2b484db5ff1e` | `revisions` | BASE TABLE |
| `public` | `alembic_version` | BASE TABLE |
| `public` | `collector_location_sources` | BASE TABLE |
| `public` | `collector_migrations` | BASE TABLE |
| `public` | `collector_resource_location_audits` | BASE TABLE |
| `public` | `collector_resource_locations` | BASE TABLE |
| `public` | `collector_resource_registry` | BASE TABLE |
| `public` | `collector_runtime_state` | BASE TABLE |
| `public` | `collector_training_locations` | VIEW |
| `public` | `forecast_experiment_models` | BASE TABLE |
| `public` | `forecast_experiments` | BASE TABLE |
| `public` | `job_runs` | BASE TABLE |
| `public` | `model_analysis_catalog` | BASE TABLE |
| `public` | `model_analysis_variants` | BASE TABLE |
| `public` | `model_artifact_blobs` | BASE TABLE |
| `public` | `model_versions` | BASE TABLE |
| `public` | `observations` | BASE TABLE |
| `public` | `open_meteo_calls` | BASE TABLE |
| `public` | `open_meteo_hourly` | BASE TABLE |
| `public` | `open_meteo_locations` | BASE TABLE |
| `public` | `open_meteo_requests` | BASE TABLE |
| `public` | `open_meteo_state` | BASE TABLE |
| `public` | `open_meteo_tasks` | BASE TABLE |
| `public` | `plants` | BASE TABLE |
| `public` | `prediction_lab_workers` | BASE TABLE |
| `public` | `predictions` | BASE TABLE |
| `public` | `settlements` | BASE TABLE |
| `public` | `source_dataset_rows` | BASE TABLE |
| `public` | `training_runs` | BASE TABLE |
| `public` | `vpp_memberships` | BASE TABLE |
| `public` | `vpp_portfolios` | BASE TABLE |
| `public` | `vpp_settlements` | BASE TABLE |
| `public` | `weather_forecast_grids` | BASE TABLE |
| `public` | `web_assets` | BASE TABLE |

## 실제 외래키 정의

- `forecast_experiment_models` · `FOREIGN KEY (experiment_id) REFERENCES forecast_experiments(id)`
- `model_versions` · `FOREIGN KEY (training_run_id) REFERENCES training_runs(id)`
- `open_meteo_hourly` · `FOREIGN KEY (request_id) REFERENCES open_meteo_requests(request_id)`
- `predictions` · `FOREIGN KEY (model_version_id) REFERENCES model_versions(id)`
- `settlements` · `FOREIGN KEY (prediction_id) REFERENCES predictions(id)`
- `vpp_memberships` · `FOREIGN KEY (plant_id) REFERENCES plants(id)`
- `vpp_memberships` · `FOREIGN KEY (portfolio_id) REFERENCES vpp_portfolios(id)`
- `vpp_settlements` · `FOREIGN KEY (model_version_id) REFERENCES model_versions(id)`
- `vpp_settlements` · `FOREIGN KEY (portfolio_id) REFERENCES vpp_portfolios(id)`

현재 기상청 정리 결과는 [구조 변경 근거](구조_변경전후와_확인근거.md)와 `reports/kma_cleanup_20261201.json`을 따른다.

기상청 미사용 자료의 실제 정리·백업 결과: [기상청_자료정리_결과.md](기상청_자료정리_결과.md).

## 컬럼·PK·UNIQUE·CHECK 원문

실제 구조 전용 SQL 덤프는 `C:/Users/jgm20/OneDrive/문서/ChatGPT/심설 이두희/db-inspection/actual-schema.sql`에 있다. 이번 변경은 행 정리만 수행했으므로 해당 컬럼·타입·PK/FK 정의는 변경하지 않았다. 덤프의 `CREATE TABLE`을 조회하면 전체 컬럼·타입·제약을 확인할 수 있다. 이 파일은 행 데이터·모델 바이너리 전체 백업과 다르다.
