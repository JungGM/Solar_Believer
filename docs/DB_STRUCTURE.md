# DB 전체 구조 · 0011

2026-12-13 적용 구조. 업무 영역은 **api / model / prediction / ess / settlement / system / web**으로 통일한다. `public`에는 Alembic 버전만 둔다. 업무 스키마 7개와 public을 합해 8개다. 원본 파티션을 접은 논리 테이블은 53개(DB 버전 포함), 뷰는 4개다. 기상청은 포함하지 않는다.

## 전체 영역 구조

![DB 전체 영역 구조](architecture/database-domains.svg)

## 데이터 처리 흐름

![수집부터 모델·예측·ESS까지 처리 흐름](architecture/data-flow.svg)

SVG는 Git에 저장한 실제 이미지다. [영역 Mermaid 원본](architecture/database-domains.mmd), [흐름 Mermaid 원본](architecture/data-flow.mmd)도 함께 제공한다. SVG 재생성은 `python -m scripts.render_architecture_diagrams`이다.

## 영역별 소유 데이터

| 스키마 | 실제 테이블/뷰와 역할 |
|---|---|
| `api` | `providers`, `assets`, `api_resources`, `api_plants`, `api_location_*`: 출처·자원·발전소·위치 |
| `api` | `measurements`: 발전 실측 / `prices`: SMP / `service_forecasts`, `api_weather_*`: GFS·JMA 예보 |
| `api` | `collection_streams`, `raw_requests`, `raw_calls`, `raw_records`, `raw_revisions`, `raw_raw_responses`: 기관별 수집 원본 |
| `api` | `raw_usage_calls/blocks/raw_responses`: API 할당량 장부. 원천 호출과 자료 형태가 달라 별도 관리 |
| `api` | `api_dataset_rows`: 원본 CSV / `api_observations`: 통합 조회 전용 뷰 / `weather_members`, `api_location_training`: 파생 조회 뷰 |
| `model` | `model_training_runs`, `model_versions`, `model_artifact_blobs`, `model_analysis_catalog/variants`: 학습·버전·파일·분석 |
| `model` | `forecast_lab_runs/models/workers`: 모델 실험·비교 평가. 기존 이름을 유지하되 소유 영역을 모델로 통일 |
| `prediction` | `forecast_auto_inputs/runs/outputs/workers`, `predictions`: 예측 입력·실행·결과 |
| `prediction` | `distributions`, `actual_comparisons`: 계산에 사용한 보정 분포와 실측 비교 스냅샷 |
| `ess` | `optimization_runs`: 입력 배터리 설정·예측 참조·계산 상태·기대 수익 / `dispatch_steps`: 시간별 충방전·SOC·경로 |
| `settlement` | `settlements`, `vpp_portfolios/memberships/settlements`: 정산·VPP |
| `system` | `ops_job_runs`, `ops_collector_state`, `ops_ingestion_history`, `ops_database_catalog` 뷰, `demo_observations`: 운영·상태·데모 |
| `web` | `web_assets`: 배포 HTML·JavaScript·CSS 등 |

`api_종류`에 해당하는 자료는 모두 `api.테이블`로 접근한다. 학습 모델과 실험은 모두 `model.테이블`이다. 기존 테이블명 일부의 `api_`, `model_`, `forecast_lab_` 접두어는 API/ORM/학습 계약을 보존하기 위해 유지한다. 별도 구 스키마나 호환 쓰기 뷰로 구조를 숨기지 않는다.

## API 원본 통합 방식

기존 기관·과거/실시간/복구별 18개 원본 스키마는 제거한다. 기관과 수집 방식은 `api.collection_streams`의 `source`, `collection_mode`, `directory`, `kind` 컬럼으로 구분한다. 기존 스키마 이름 문자열은 과거 호출 ID 및 이력과 연결하는 안정적인 `stream_id`로만 남는다.

같은 원본 종류는 `api.raw_*` 부모 테이블로 통합한다. 스트림별 데이터는 모두 **같은 api 스키마 안의 파티션**으로 저장한다. 예: `api.raw_records` 아래 `api.raw_koen_live_records`. 파티션에서 기존 출처별 요청 ID와 `(day,resource)` 키를 유지해 재수집 중복 처리를 보존한다. 수집기는 자기 파티션에 쓰고 전체 감사는 부모 테이블에서 수행한다. 새 원천을 등록해도 최상위 스키마는 늘어나지 않는다.

수집 원문 JSON·압축 응답과 발전 실측·시장 가격·예보의 전용 테이블은 역할이 다르다. 원문을 보존하면서 서비스 숫자값과 단위를 따로 조회한다. 확인되지 않은 발전 단위는 `unverified`로 두며 임의 kWh 환산을 하지 않는다.

## 주요 연결 관계

```mermaid
erDiagram
    providers ||--o{ api_resources : source
    assets ||--o{ api_resources : scope_id
    assets ||--o| api_plants : id
    api_resources ||--o{ measurements : "source + scope_id"
    collection_streams ||--o{ raw_records : stream_id
    collection_streams ||--o{ raw_raw_responses : stream_id
    model_training_runs o|--o{ model_versions : training_run_id
    model_versions ||--o{ forecast_auto_runs : "version + sha256"
    forecast_auto_inputs ||--o{ forecast_auto_runs : input_sha256
    forecast_auto_runs ||--o{ forecast_auto_outputs : run_id
    forecast_auto_outputs o|--o{ optimization_runs : forecast_id
    optimization_runs ||--o{ dispatch_steps : run_id
    optimization_runs ||--o| distributions : ess_run_id
    optimization_runs ||--o| actual_comparisons : ess_run_id
```

선은 주요 실제 FK다. 파티션에 상속된 FK는 부모 FK와 중복 집계하지 않아야 한다.

## ESS와 예측 검증

- 지속적인 실측이 확보된 발전소만 기존 적격성 검사로 허용한다. 발전소 전체를 ESS 대상으로 넣지 않는다. 적격 여부는 요청 시 최신 자료로 재검사한다.
- SDP 계산 시작 시 `running`을 저장한다. 충방전/SOC·확률분포·실측 비교와 `completed` 상태는 같은 트랜잭션에서 확정한다. 실패 시 `failed`를 저장하며 부분 결과를 노출하지 않는다.
- 결과에 `run_id`를 반환한다. `/api/v1/ess/runs/{run_id}`에서 상태와 확정 결과를 조회할 수 있다. 웹의 계산 중 표시와 완료 결과 적용 흐름은 유지한다.
- 배터리 설정은 당시 요청 스냅샷에 저장한다. 아직 별도 배터리 자산 등록/실제 장치 제어 기능은 없다. 수동 입력 시뮬레이션은 저장된 발전소 예측과 구분해 `forecast_id=NULL`로 기록한다.
- 과거 오차로 보정한 예측 중심 분포를 사용한다. 실측 비교는 계산 시점의 스냅샷이다. 나중에 들어온 실측은 재계산 시 새 비교로 저장하며 기존 스냅샷을 덮어쓰지 않는다.
- ESS 수익을 기존 정산 장부에 자동 반영하는 연결은 아직 없다. 구조도에 점선으로 구분한다.

## 구조와 검증 자료

- [적용 결과](DB_UNIFIED_0011_20261213.md)
- [SQL 스냅샷](db/schema_20261213_0011.sql)
- [운영 건수 스냅샷](db/runtime_snapshot_20261213_0011.json)
- [테이블·컬럼·키 카탈로그](db/catalog_20261213_0011.json)
- `python -m scripts.db_explorer`: 실행 DB를 직접 읽는 로컬 읽기 전용 탐색기

이전 `0010` 문서와 같은 날짜의 접미사 없는 스냅샷은 당시 구조의 역사 기록이다. 현재 구조는 `0011` 자료를 따른다.
