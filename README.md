> **2026-12-22 프로젝트 종료:** [최종 보고서·최종 PPT·편집 원본](docs/final/README.md). 아래의 실행·접속 설명은 종료 전 기록입니다.

> 현재 DB 구조는 **0011**의 `api / model / prediction / ess / settlement / system / web`입니다. [전체 구조와 두 이미지](docs/DB_STRUCTURE.md), [적용 검증](docs/DB_UNIFIED_0011_20261213.md).

# Solar Believer

태양광 발전량을 수집하고 GFS/JMA 예보로 학습·예측 실험·실측 비교를 하는 프로젝트입니다.
기준일은 **2026-12-01 KST**, 이 PC의 실제 실행 원본은 **`C:/Users/jgm20/Solar_Believer`**입니다.
OneDrive 작업 폴더의 동명 저장소는 이전 복사본으로 실행 구성이 다릅니다.

## 다른 컴퓨터에서 접속

**웹사이트: [Solar Believer HTTPS](https://solar-believer.taild248cf.ts.net)** — 2026-12-07 KST 인터넷 공개 경로 연결 확인.

DB와 서버는 기존 PC에 그대로 있으며, 서버 PC·인터넷·Docker·웹·터널이 실행 중이면 다른 컴퓨터의 브라우저에서 접속할 수 있습니다.
Tailscale Funnel 고정 주소를 사용합니다. 같은 기기 등록과 DNS 이름을 유지하면 터널 재시작 후에도 같은 주소를 사용합니다.
현재 주소 확인·시작·중지는 [HTTPS 접속 안내](docs/HTTPS_ACCESS.md)를 확인하세요.
같은 네트워크에서는 `http://<서버 IP>:3000`으로도 접속합니다. 웹 포트는 기본적으로 모든 인터페이스에서 수신하며, `.env`의 `WEB_BIND_ADDRESS=127.0.0.1`로 로컬 접속만 허용할 수 있습니다.

## 필요한 문서 바로 찾기

**2026-12-12 최신 인계:** [PPT·실제 SQL 구조·현재 코드 상태](docs/HANDOFF_20261212.md),
[최신 상태](docs/STATUS.md), [편집 가능한 PowerPoint](docs/presentations/10team_solar_believer.pptx).
현재 실행 DB와 코드는 0011의 7개 업무 영역 구조를 사용합니다. 위 인계 문서는 당시 기록입니다.

| 알고 싶은 내용 | 문서 |
|---|---|
| 전체 구조·Docker·내 PC 저장 위치 | [현재 시스템 구조](docs/현재_시스템_구조.md) |
| 모델 파일·학습·실제 추론 경로 | [예측모델 위치와 실행 흐름](docs/예측모델_위치와_실행흐름.md) |
| DB 테이블별 역할·실제 목록 | [DB 테이블과 보존 범위](docs/DB_테이블과_보존범위.md) |
| 수정할 코드와 문서 찾기 | [파일별 역할 안내](docs/파일별_역할안내.md) |
| 초기 구상과 바뀐 점·점검 근거 | [구조 변경 전후와 확인 근거](docs/구조_변경전후와_확인근거.md) |
| 설치·기관별 수집 실행 | [Docker 실행 안내](docs/DOCKER.md), [기관별 수집기](docs/COLLECTOR_SERVICES.md) |
| 웹 예측 요청·입력·평가 계약 | [웹 예측 실험](docs/PREDICTION_LAB.md) |
| 기존 DB 백업·다른 PC 복원 | [PostgreSQL 인계](docs/POSTGRES_HANDOFF.md) |

## 발표용 구성도

- [전체 구조와 외부 데이터 흐름](docs/발표용_전체구조와_데이터흐름.md)
- [Docker 내부구조](docs/도커_내부구조.md)
- [PostgreSQL 내부구조 상세](docs/DB_내부구조_상세.md)

## DB 구조와 ESS 대상

- [현재 DB 영역·이름 규칙·ERD·이전 이름 대응표](docs/DB_STRUCTURE.md)
- [현재 구조 개편·검증 결과](docs/DB_UNIFIED_0011_20261213.md)
- ESS는 최근 7개 완료일의 연속 실측이 확인되는 발전소만 선택·실행할 수 있습니다.

## 현재 구현

- 발전사 5곳의 발전량, Open-Meteo 경유 GFS/JMA 예보와 원천 이력을 PostgreSQL에 저장합니다.
- 등록 모델 20개가 DB `model_versions`·`model_artifact_blobs`에 있습니다. 호스트 파일은 해시 확인 후 DB 바이트에서 복원할 수 있습니다.
- 웹의 자동 예측은 호스트 실행기가 `forecast.forecast_auto_*`에 보관합니다. 기존 수동 실험 이력은 `forecast.forecast_lab_*`에 보존합니다.
- 기존 `jobs.py` 예약 추론·월별 재학습은 아직 실제 모델에 연결되지 않았습니다. 운영 `predictions` 0행과 웹 실험 결과를 혼동하지 않습니다.
- 별도의 호스트 자동예측 실행기가 입력 동결·모델별 추론·시간별 결과 저장을 수행합니다. 현재 웹의 발전량 예측은 이 저장 결과를 조회합니다. [자동예측](docs/AUTO_FORECAST.md)을 참고하세요.
- [ESS 운영 시뮬레이터](docs/ESS_SIMULATOR.md)는 저장 예측과 SMP를 사용한 모의계산입니다. 실제 ESS 운전·확정 정산 엔진은 아닙니다.
- 기상 입력은 GFS/JMA를 사용합니다. 미사용 기상청 관측·예보 자료는 사용자 요청에 따라 백업 후 정리했습니다. 결과는 [변경 근거](docs/구조_변경전후와_확인근거.md)에 기록합니다.
- 발전량 실측·SMP·기존 VPP/정산 스키마·모델·예측 실험은 보존합니다. 실제 정산 엔진은 미구현입니다.

현재 결과는 발전소·원천 단위·좌표·입수시각 검증이 필요한 실험입니다. `prediction_raw`를 임의로 kWh로 바꾸지 않습니다.
과거 고정 lead 예보 재현과 당시 실제 운영 예측 성능을 구분합니다. 일부 날짜의 최신 자료가 있다고 전기간·전체 발전소 수집 완료를 뜻하지 않습니다.

## 실행과 저장

기존 데이터가 있는 PC에서는 [Docker 실행 안내](docs/DOCKER.md)를 따라 DB를 보존하며 업데이트합니다.
DB `0011`은 API·모델·예측·ESS·정산·시스템·웹의 7개 영역으로 통합하고, 수집 원본 파티션과 ESS 계산 이력을 관리합니다. 코드와 DB를 함께 업데이트하는 방법은 [DB 구조와 적용 절차](docs/DB_STRUCTURE.md)를 따릅니다.
모델 실행기는 Compose 서비스와 별개이며 [웹 예측 실험](docs/PREDICTION_LAB.md)의 호스트 시작 방법을 확인합니다.

- 웹: [localhost:3000](http://localhost:3000)
- API: [localhost:8000/docs](http://localhost:8000/docs)
- DB: 이 PC의 Docker 볼륨 `solar-believer_postgres_data`; 점검 시 로컬 접속 포트 `5433`.
- SQL은 DB를 다루는 명령어입니다. 구조 전용 `.sql` 파일에는 실제 데이터 전체가 들어 있지 않습니다.

기존 문서의 과거 목표·실행 설명은 [초기 README 기록](docs/archive/README_초기실행안내.md)에 보존합니다.
과거 검증 결과는 해당 날짜의 기록이며 [현재 구조](docs/현재_시스템_구조.md)보다 우선하지 않습니다.
