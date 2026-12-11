# 실제 DB와 이름 개편 대응표

2026-12-12 실제 DB: PostgreSQL 17.7 / solar_believer / Alembic 0007.
작업 코드에는 이름을 주제별로 묶는 0008 migration이 준비되어 있다.
SQL과 JSON 스냅샷은 코드의 희망 구조가 아니라 추출 당시 실제 DB를 나타낸다.

| 주제 | 0007 실제 이름 | 0008 이름 |
|---|---|---|
| API 시간별 값 | observations | api_observations |
| API 자원 목록 | collector_resource_registry | api_resources |
| 예보 위치 | open_meteo_locations | api_weather_locations |
| 예보 요청·시간별 값 | open_meteo_requests / open_meteo_hourly | api_weather_requests / api_weather_hourly |
| 원천·진행 상태 | collector_* / collector_runtime_state | api_generation_* 등 / ops_collector_state |
| 학습 기록 | training_runs | model_training_runs |
| 모델 버전·바이너리 | model_versions / model_artifact_blobs | 동일 |
| 자동예측 입력·실행·결과 | auto_forecast_inputs/runs/outputs/workers | forecast_auto_inputs/runs/outputs/workers |
| 수동 실험·모델별 결과 | forecast_experiments / forecast_experiment_models | forecast_lab_runs / forecast_lab_models |

전체 대응은 [db_layout.py](../../scripts/db_layout.py), 실제 FK·컬럼·건수는
[2026-12-12 카탈로그](runtime_snapshot_20261212.json)를 따른다.

## 실제 연결 관계 — 0007 기준

```mermaid
flowchart TD
    request[open_meteo_requests] -->|request_id FK| weather[open_meteo_hourly]
    train[training_runs] -->|training_run_id FK| model[model_versions]
    model -. sha256 논리 조인 .-> blob[model_artifact_blobs: BYTEA]
    model -->|model_version_id FK| pred[predictions]
    pred -->|prediction_id FK| settlement[settlements]
    experiment[forecast_experiments] -->|experiment_id FK| detail[forecast_experiment_models]
    inputs[auto_forecast_inputs] -->|input_sha256 FK| runs[auto_forecast_runs]
    runs -->|run_id FK| outputs[auto_forecast_outputs]
```

이 외 실제 FK는 VPP membership의 plant/portfolio, VPP settlement의 model_version/portfolio다.
총 11개를 카탈로그에서 확인했다. scope_id·locations.members·location_id/target_at는
코드에서 조인하는 키이며 모두 물리 FK인 것은 아니다.

## 특성공학과 저장 경계

API 원천 조회 → 호스트 Python 계산 → 모델 입력 행렬이다.
계산 행렬은 호스트 `artifacts/.../features.parquet`, DB에는
`model_versions.feature_schema`와 예측 입력 스냅샷·해시를 보관한다.
별도 특성 행렬 SQL 테이블이 있다고 설명하지 않는다.
모델 바이너리는 `model_artifact_blobs.content`의 BYTEA로 보관한다.
현재 자동예측 결과와 기존 수동 실험 결과를 구분하며 둘 다 보존한다.

## 내보낸 파일

- [2026-12-12 구조 SQL](schema_20261212.sql): 데이터 행이 없는 schema-only 덤프.
- [2026-12-12 상태 JSON](runtime_snapshot_20261212.json): 당시 버전·모델·관계·건수.
- [2026-12-11 빈 DB 구조 복원 검사](schema_restore_check_20261211.json): 139개 테이블·11개 FK 복원 확인.
- 12월 11일 파일도 이전 시점 비교용으로 보존한다.

다시 추출: `python -m scripts.export_project_snapshot --stamp YYYYMMDD`.
스냅샷 조회는 읽기 전용이다. 구조 SQL에는 전체 행·API 키·DB 비밀번호를 넣지 않는다.
`estimated_rows`와 정확한 `exact_counts`를 구분한다.
0008 적용 후에는 다시 추출해 최신 파일과 문서의 적용 상태를 갱신한다.
