# 기관별 Docker 수집 구성 (2026-12-01)

실제 운영 폴더는 `C:\Users\jgm20\Solar_Believer`이다. OneDrive 아래 이전 사본의
GFS 상태 파일은 현재 Docker 운영 상태를 나타내지 않는다.

## Docker 표시 이름

| 컨테이너 | 역할·원천 |
|---|---|
| solar-web-frontend | 사용자 웹 화면 (`web-frontend` 서비스) |
| solar-web-backend | FastAPI 웹 백엔드 (`web-backend` 서비스), 외부 자료 수집기와 구분 |
| solar-db-postgres | 기존 PostgreSQL, 기존 볼륨 유지 |
| solar-jobs-scheduler | 예측·학습 예약 작업. 외부 API 수집 예약은 제거 |
| solar-setup-database | DB 구조 적용 후 종료 |
| solar-setup-web-assets | 웹 자산 게시 후 종료 |
| solar-collect-koen | 한국남동발전 |
| solar-collect-kospo | 한국남부발전 |
| solar-collect-komipo | 한국중부발전 |
| solar-collect-iwest | 한국서부발전 |
| solar-collect-ewp | 한국동서발전. 제공처가 갱신하는 공개 데이터셋 전체 페이지를 대조 |
| solar-collect-kpx-smp | 전력거래소 SMP |
| solar-collect-noaa-gfs | NOAA GFS Global, Open-Meteo API 경유 |
| solar-collect-jma | 일본 기상청 JMA GSM, Open-Meteo API 경유 |
| solar-sync-locations | 출처가 확인된 발전소 좌표 동기화 |

한국 기상청 KMA 서비스·실행 스크립트·CLI 경로는 운영 구성에서 제거했다.
기존 KMA 및 다른 과거 자료는 삭제하지 않는다. 공통 저장·파싱 모듈은 현재 수집기에서도 사용하므로 유지한다.
기존 통합 `collector`, `open-meteo-collector`, `ewp-collector`와 독립 과거 복구 컨테이너는 새 구성으로 대체한다.

## 최신 조회와 과거 누락 복구

각 발전사 프로세스는 최신 조회를 먼저 실행하고 남은 호출 예산으로 미수집 과거 범위를 복구한다.
기본 CLI는 최신 조회만 하며 현재 Compose의 `--recover-missing`은 이번 복구를 명시적으로 활성화한다.
기관별 잠금·스케줄 상태를 분리하고 기존 원천 저장 경로는 유지하여 중복 전체 수집을 피한다.
실패·빈 응답은 1시간 뒤 제한된 횟수로 재시도하며 남은 공백을 완료로 바꾸지 않는다.
기존 `generation_gap_repair_20261127/plan.json`의 미완료 요청은 발전사별 작업으로 이전한다.

GFS·JMA는 각각 최신 예보를 먼저 조회한다. 과거 복구 범위는 프로세스 시작일에 고정하며
해당 범위의 pending/error 작업을 처리한 뒤 최신 조회만 계속한다. 재시작 시 DB 완료 기록에서 이어받는다.
두 모델은 같은 Open-Meteo 호출 장부와 PostgreSQL 트랜잭션 잠금을 사용한다.
분리 실행으로 제공처 한도가 두 배가 되지 않는다. 최신 예보용 호출 예산을 먼저 남긴다.

원본 응답·발표/대상시각·개정 이력·실제 수신 시각·원천 레코드와 서비스 관측값은 PostgreSQL에 저장한다.
기상은 `api_weather_requests`, `api_weather_hourly`, `api_weather_tasks`에 저장한다.
격자 전체를 받는 이전 사본의 NOAA GRIB 수집기와 발전소 좌표별 Open-Meteo 수집기를 혼동하지 않는다.
과거 Open-Meteo 자료는 고정 24/48시간 선행 자료이며 특정 일일 발표분과 동일하지 않다.
NULL과 제공되지 않는 변수는 보존한다. 수집 완료는 모든 변수가 존재한다는 뜻이 아니다.

## 상태 확인

```powershell
docker compose --profile collector ps -a
docker compose logs --tail 20 collect-noaa-gfs collect-jma
docker compose logs --tail 20 collect-koen collect-kospo collect-komipo collect-iwest collect-ewp
```

기관별 스케줄은 `data/continuous_collection/<기관>_collector_status.json`,
과거 공백 복구는 `<기관>_missing_recovery_status.json`과 기존 큐 파일에 기록한다.
GFS·JMA 상태는 `data/open_meteo/<모델>_collector_status.json` 및 DB `api_weather_state`의
`status:<모델>`에 각각 기록한다. `status`에는 웹 호환용 합산 상태도 남긴다.
파일은 보조 상태이며 원천 자료·누락 여부의 기준은 PostgreSQL이다.

서버·PC 종료 중에는 수집할 수 없다. Docker 시작 후 `restart: unless-stopped`로 재개한다.
제공처가 아직 발표하지 않은 날짜나 API가 반환하지 않는 값은 만들지 않는다.
