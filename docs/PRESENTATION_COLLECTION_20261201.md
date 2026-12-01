# 수집 운영 개편 발표 참고 기록 — 2026-12-01 KST

## 변경 목적

Docker 화면에서 각 프로세스의 역할과 자료 출처를 식별하고, 최신 자료 수집이
과거 수집에 밀리지 않도록 운영 구성을 정리했다. 기존 PostgreSQL 자료를 유지하며
기관별 수집과 미수집 범위 복구를 분리해 관리한다.

## 변경 전후

| 항목 | 이전 | 변경 후 |
|---|---|---|
| 발전량·SMP | 하나의 통합 수집기 | 발전사 5곳과 전력거래소 각각 독립 프로세스 |
| 기상예보 | 하나의 Open-Meteo 프로세스에서 GFS·JMA 혼합 | GFS·JMA 각각 독립 프로세스 |
| 수집 순서 | 일부 과거 범위 우선·고정 종료일 | 최신 예보 우선, 미수집 과거 범위는 고정 범위 복구 |
| 기상청 KMA | 보존된 실행 경로·서비스 | 운영 서비스·시작 스크립트·CLI 경로 제거, 기존 DB 자료 보존 |
| 화면 표시 | api/web/db/worker/location-sync/migrate | web-backend/web-frontend/db-postgres/job-scheduler/sync-locations/setup-database |
| 호출 한도 | 통합 프로세스 내부 집계 | 기관별 기존 장부 유지, Open-Meteo는 두 모델의 공통 예산을 트랜잭션 잠금으로 예약 |
| 상태 기록 | 통합 상태 | 기관별 스케줄·복구 상태, 모델별 DB 상태와 합산 상태 |

## 실제 서비스 구성

```mermaid
flowchart LR
    Providers[남동·남부·중부·서부·동서 발전 / 전력거래소] --> Generation[기관별 collect 서비스 6개]
    OpenMeteo[Open-Meteo API] --> GFS[collect-noaa-gfs]
    OpenMeteo --> JMA[collect-jma]
    Generation --> DB[(db-postgres)]
    GFS --> DB
    JMA --> DB
    Locations[sync-locations] --> DB
    DB --> Backend[web-backend / FastAPI]
    Backend --> Frontend[web-frontend]
    Jobs[job-scheduler / 예측·학습 예약] --> DB
```

GFS와 JMA의 모델 제공 기관은 각각 NOAA와 일본 기상청이고 실제 HTTP 접속 제공처는 Open-Meteo다.
한국 기상청 KMA와 일본 기상청 JMA를 구분한다.
`setup-database`와 `setup-web-assets`는 상시 수집 서버가 아니라 필요할 때 실행하는 준비 작업이다.

## 저장과 복구 방식

- 원본 응답·요청 인자·해시·실제 수신시각·수정 이력과 원천 레코드를 PostgreSQL에 저장한다.
- 발전량 수신은 서비스 관측 테이블에도 반영한다. 기상은 `open_meteo_requests`,
  `open_meteo_hourly`, `open_meteo_tasks`, `open_meteo_state`에 저장한다.
- 최신 조회를 먼저 처리한 뒤 미수집 범위를 복구하며, 제공처 오류·빈 응답은 상태와 제한된 재시도를 남긴다.
- 기존 독립 발전량 복구 계획의 미완료 요청은 각 발전사 수집기에서 이어받는다.
- DB 서비스명을 바꾸면서도 기존 `solar-believer_postgres_data` 볼륨을 그대로 연결했다.
  교체 전후 PostgreSQL system identifier가 같음을 확인했다.
- 기존 내부 주소 `db`와 `api`는 네트워크 별칭으로 유지하여 수집기와 웹 프록시 연결을 보존했다.

## 검증 근거

- 기관별 분리·좌표 매핑 관련 PostgreSQL 격리 스키마 테스트와 예약 작업 테스트 67개 통과.
- GFS/JMA의 모델별 중복 실행 방지와 서로 다른 모델의 동시 실행을 확인했다.
- 두 모델이 동시에 호출 예산을 예약할 때 공통 한도를 초과하지 않는 회귀 검증을 추가했다.
- Compose 구성 검증, 수정 Python 파일 Ruff 검사 통과.
- Docker 서비스명 변경 후 웹 HTTP 200, 백엔드 readiness ready, PostgreSQL healthy 확인.
- 로컬 접속 포트는 웹 3000, 백엔드 8000, PostgreSQL 5433으로 확인했다.
- 운영 DB에서 새 GFS 수신 및 두 모델의 과거 응답 추가 저장을 확인했다.
- 2026-12-01 15:18 KST 상태 확인에서 두 모델의 과거 작업 중 pending/error 상태는 0건이었다.
  이는 해당 시점 DB 작업 큐 기준이며 원천의 모든 변수·발전소·기간이 완전하다는 뜻은 아니다.

## 발표 시 구분할 한계

- 고정 24/48시간 선행 과거 예보는 특정 일일 발표분과 동일한 자료가 아니다.
- NULL·미제공 변수는 원본대로 남긴다. partial/unavailable 응답을 완전한 값으로 채웠다고 설명하지 않는다.
- 발전량 공백에는 제공처 오류와 호출 한도 대기가 남을 수 있다.
  동서발전은 공개 데이터셋의 최신 게시 범위를 그대로 따른다.
- 수집 코드 업로드가 운영 DB 자체의 업로드를 의미하지 않는다. DB 이전에는 별도 백업·복원이 필요하다.
- 이전 OneDrive 체크아웃의 NOAA GRIB 상태 파일과 현재 운영 폴더의 Open-Meteo 기반 GFS 기록을 구분한다.

실행 방법과 상세 서비스 표는 [기관별 구성](COLLECTOR_SERVICES.md),
[Docker 운영 안내](DOCKER.md)를 참고한다. 이 기록은 발표 자료 제작을 위한 구현·검증 근거이며 모델 정확도 개선 결과를 주장하지 않는다.
