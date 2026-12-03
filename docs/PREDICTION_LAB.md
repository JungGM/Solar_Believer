# 웹 예측 실행과 실측 비교

웹: `http://localhost:3000/?page=forecast&demo=false`

발전소·KST 대상일·복수 모델을 선택해 실행한다. 저장된 모델 변형은 자동 목록에 반영된다. 선택 모델 모두가 학습한 발전소만 실행할 수 있다. 결과 화면은 DB에 저장한 시간별 예측을 같은 시간의 원천 실측과 비교한다.

## 실행 환경

API는 작업을 PostgreSQL 큐에 넣고, 모델 라이브러리가 설치된 호스트 `.venv`의 별도 실행기가 처리한다. Docker API 이미지에는 대용량 추론 라이브러리를 추가하지 않았다.

```powershell
docker compose build web-backend setup-database setup-web-assets
docker compose run --rm --no-deps setup-database
docker compose up -d --no-deps web-backend
docker compose run --rm --no-deps setup-web-assets
# 최초 1회: 기존 Ver1 원본 두 파일도 검증 후 DB에 등록
.venv/Scripts/python.exe -m scripts.prepare_prediction_lab
powershell -ExecutionPolicy Bypass -File scripts/start_prediction_lab.ps1
```

실행기는 숨김 프로세스로 계속 실행된다. PC 재시작 뒤에는 다시 시작해야 한다. DB advisory lock으로 실행기 중복 처리를 방지한다. 로그는 `data/prediction_lab/worker.log`, `worker-error.log`. 화면의 실행기 상태가 연결됨이면 실행 가능하다.

## 입력과 평가 계약

- 실행 시 선택 모델 정의·revision과 원본 파일 SHA-256을 고정한다. 파일 바이트는 DB에도 저장되어 있다. 이후 모델 설정 변경·삭제는 기존 예측 기록에 영향을 주지 않는다.
- 최신 예보 실험은 등록된 좌표의 JMA/GFS를 갱신하고, 입력 동결 시각까지 수신한 최신 예보를 사용한다. 두 번째 예보 입력은 동결 시각보다 24시간 이전에 보관된 최신 스냅샷이다. 학습의 고정 lead 예보와 다른 운영 입력이므로 검증된 운영 성능으로 해석하지 않는다.
- 과거 재현은 보관된 24/48시간 lead 예보를 사용한다. 예측 자체는 현재 수행하므로 당시 실제 운영 예측 실적으로 간주하지 않는다. 학습 종료일 이후 날짜만 허용한다. 제거한 정적 '11월 전방 평가' 화면과 별개로, 사용자가 선택한 날짜의 실행 기록이다.
- 예보 구간은 발전량 시간 시작에 대응하는 시간 종료 예보를 연결한다. 기본 예보 24시간이 없으면 해당 모델은 실패 이유를 남긴다. 추가 입력의 결측은 모델에 남겨 원래 전처리를 따른다.
- 예측 입력에는 발전량 실측을 읽지 않는다. 예보 값·수신 시각·요청 근거·좌표·입력 SHA-256을 저장한다. 수동 고정 비중은 개별 모델 출력에 적용하며 재학습하지 않는다.
- 단위 확정 전까지 발전량·MAE·편향은 **원천 단위**이다. kWh로 임의 변환하지 않는다.
- 모든 완료 모델에 공통으로 예측·유효 실측이 있는 시간으로 MAE/RMSE/WAPE/편향을 계산한다. 실제 0은 포함하고 미수집은 제외한다. 실측 합이 0이면 WAPE는 비워 둔다. 미래 수신 실측과 데모 데이터는 제외한다.
- 실측 수집 이후 결과 조회 시 지표가 갱신된다. 예측은 다시 계산하거나 덮어쓰지 않는다.

## 실제 실행 확인 (2026-12-01 KST)

- 예천태양광 `KOEN_9978`, 2026-11-22: Ver1_1~Ver4_2 총 8개 모두 24시간 저장, 실제 24시간과 비교.
- 동일 발전소 2026-12-02: 최신 예보 갱신 후 8개 모두 예측 저장. 실측은 도착 전이므로 평가 대기.
- 2026-11-23: JMA 모델 4개 완료, GFS 모델 4개는 기본 예보 23/24시간으로 실패 사유 표시. 불완전 입력을 정상 결과로 표시하지 않는 경로도 확인.

주요 회귀 검증: `backend/tests/test_prediction_lab.py` (SQLite와 격리 PostgreSQL 스키마), 기존 모델 CRUD·자동 등록·모델 파일·웹 자산 테스트.
