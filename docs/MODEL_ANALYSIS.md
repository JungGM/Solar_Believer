# 모델 구조·평가 및 DB 비중 편집

웹: `http://localhost:3000/?page=models&demo=false`.

## 모델 계열과 세부 모델

개별 모델의 이름·종류·입력 변수·학습 설정·전처리가 같은 구성을 한 계열로 묶는다.
현재 기존 산출물 Ver1은 웹의 Ver1_1, 기존 Ver2는 웹의 Ver1_2다.
두 모델의 전문가 구성은 같지만 동적 게이트 깊이·입력·트리 수는 다르다.
학습 산출물 파일명과 원래 실험 기록은 변경하지 않았다.

DB 모델 정의는 각자 `experts` 배열을 가진다. 구조도는 이 배열 길이로 행과 연결선을
생성하며 개별 모델 수를 8개로 고정하지 않는다. 알려지지 않은 모델 종류·추가 입력은
일반 이름으로 표시하므로 새로운 모델 정의도 표현할 수 있다.

## 화면 동작

- 계열 → 세부 모델 선택. 구조도의 특성공학·개별 모델·비중·최종 결합을 누르면 아래 상세가 바뀐다.
- 비중 직접 조절: 슬라이더/숫자 입력을 합계 1로 정규화하고 독립 시험 예측을 다시 결합한다.
- 새 세부모델 추가: 현재 구성을 복사해 같은 계열의 다음 번호로 DB에 저장한다.
- 수정 저장: 선택 모델의 비중과 재계산한 지표를 갱신한다. 편집 비중은 고정 비중으로 명시한다.
- 삭제: 확인 후 DB 행을 실제로 삭제한다. 초기화 명령 재실행으로 삭제한 행을 복구하지 않는다.
- 저장된 모델의 초기 비중을 복원하는 버튼은 저장 전 편집만 취소한다.

저장·삭제는 웹의 모델 정의와 비중을 대상으로 한다. 원래 joblib이나 운영 추론 파이프라인을
다시 학습하거나 교체하지 않는다. 학습된 동적 게이트와 수동 고정 비중은 서로 다른 동작이다.
DB 갱신·삭제는 revision으로 충돌을 검사하며, 번호 할당은 카탈로그 행 잠금으로 직렬화한다.

## 지표

독립 시험: 2026-07-01~2026-10-31, 전체 109,056행 / 주간 58,132행.
주간은 학습 코드와 동일하게 태양 고도가 0도보다 큰 표본이다.

- 발전소 선택: 원천 단위 MAE/RMSE와 WAPE를 표시한다. kWh 인증값이 아니다.
- 전체 선택: 발전소별 초기 학습 실측의 99백분위로 정규화한 MAE/RMSE.
- 발전소별 WAPE = `100 × sum(abs(prediction - actual)) / sum(abs(actual))`.
- 전체 WAPE = 발전소별 WAPE의 산술평균. 원천 단위가 달라 발전소 원시값은 서로 더하지 않는다.
- 실측 0인 시간도 오차 합에 포함한다. 발전소 전체 실측 합이 0이면 그 발전소 WAPE는 null로 제외한다.

동적 Ver1_2의 주간 정규화 MAE는 0.115964, 발전소별 WAPE 평균은 49.35%다.
기존의 기준모델 대비 오차 감소율을 실제 오차율로 표시하지 않는다.
수동 비중의 시험 지표는 해당 시험 자료를 보고 탐색한 결과이며 새로운 독립 검증이 아니다.

## 파일과 배포

```powershell
.venv/Scripts/python.exe -m scripts.export_model_web_report
docker compose build api migrate web-publish
docker compose run --rm --no-deps migrate
docker compose run --rm --no-deps api python -m backend.app.seed_model_analysis /app/data/model_analysis/catalog.json
docker compose up -d --no-deps api
docker compose run --rm --no-deps web-publish
```

내보내기는 기존 독립 시험 산출물만 사용한다. 원시 시험 행은 프런트엔드 번들에 넣지 않는다.
서비스의 읽기 전용 `data/model_analysis/test_predictions.npz`와 `catalog.json`에서 비중 재평가 자료를 읽는다.
웹 초기화용 템플릿은 `frontend/src/modelCatalog.json`에 있으며 실제 목록은 항상 DB에서 조회한다.
DB가 비어도 템플릿에서 명시적으로 새 모델을 추가할 수 있다.

`model_analysis_catalog`, `model_analysis_variants`는 PostgreSQL 백업에 포함된다.
파일의 초기화와 DB의 사용자 저장 설정을 구분하며 배포 시 사용자 편집을 덮어쓰지 않는다.

## 검증

- 모델 CRUD·재계산·0 분모·잘못된 비중·revision 충돌·삭제 후 재초기화 방지 및 웹 DB 제공: SQLite/격리 PostgreSQL 18개 통과.
- 개별 모델 1·3·11·24개의 구조도 서버 렌더 확인.
- 실제 웹에서 비중 편집, 추가, 수정 저장, 새로고침 유지, 개별 모델 상세를 확인.
- 임시 검증 모델을 API로 삭제하고 DB에서도 행이 사라짐을 확인. 기본 2개 모델은 유지.
- 홈·내일 예측·발전기 이력·실적 화면에 VPP 표시가 없음을 확인.
