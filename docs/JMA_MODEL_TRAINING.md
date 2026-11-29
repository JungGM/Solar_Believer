# JMA 태양광 예측 모델 학습

2026-11-29 사용자 지시: DB에 저장된 JMA 예보를 사용하여 2022-01-01부터 2026-10-31까지 학습한다.
주제별 개별 예측 모델과 최종 출력을 내는 스태킹 모델을 구분한다.

## 개별 모델과 최종 모델

| 스태킹 입력 전문가 | 알고리즘별 설계 |
|---|---|
| 일사구름_LightGBM | 태양 위치·맑은하늘·구름 보정·일사 예보. native missing 및 leaf-wise 상호작용 |
| 예보변화_XGBoost | 24/48시간 전 예보, 두 예보의 차이. 행·특성 subsampling |
| 온습도_CatBoost | 기온·습도·이슬점·발전소 native category. 범주 정보와 비선형 교호작용 |
| 태양물리_HistGBR | 태양 위치와 맑은하늘·구름 물리 근사를 기준으로 잔차 학습 |
| 구름레짐_ExtraTrees | 구름·습도·강수·예보변화. 무작위 threshold와 bagging |
| 풍속강수_RandomForest | 풍속 벡터·강수·적설·기압·태양 위치. bagging |
| 태양주기_Ridge | 시간·계절 sin/cos, 태양·구름 근사, 정규화 입력 및 선형 규제 |
| 온도일사_MLP | 표준화한 온도·일사·습도 입력, 온도-일사 파생값, 은닉층 비선형 결합 |

개별 전문가 출력은 최종 출력이 아니다. 최종 `Ver1`, `Ver2`는 모든 전문가 예측을 입력으로 받는
**동적 비선형 스태킹 모델**이다. Ver1은 간결한 날씨·시간 조건의 얕은 비선형 게이트,
Ver2는 확장된 기상·예보변화 조건의 깊은 비선형 게이트를 사용한다.

각 게이트는 과거 전용 OOF에서 해당 전문가의 절대오차를 학습한다.
예측 오차를 음수로 바꾸고 temperature softmax를 적용하여, 입력마다 합이 1인 양의 가중치를 만든다.
기상조건·시간대·계절·전문가 불일치에 따라 비중이 바뀐다.

## 시간과 단위

- 발전 실측은 구간 시작, 일사·강수 예보는 앞선 한 시간의 구간 끝을 기준으로 정합한다.
- JMA `historical_fixed_lead` 1일/2일 자료만 사용한다. 관측/재분석을 예보로 대체하지 않는다.
- DB 원천은 Open-Meteo Previous Runs API의 `jma_gsm`이다.
- `reference_at`은 기존 수집기가 대상시각에서 lead를 뺀 참조값이다. 실제 발표 시각을 인증하지 않는다.
- 따라서 **고정 24/48시간 전 예보의 과거 모의 검증**이며 전날 하나의 발표본으로 내일 전체를 예측한 운영 검증이 아니다.
- 결측 발전량과 음수·비정상값은 학습 정답에서 제외한다. 결측 일사량을 0으로 채우지 않는다.
- 유한한 양의 극단값은 원본·평가 정답에서 제거하지 않는다. 각 적합 시점의 학습 정답만으로 구한
  99.99백분위에서 학습용 응답을 winsorize하여 제곱오차 학습이 소수 극단값에 지배되지 않게 한다.
  검증·시험 정답은 이 처리를 적용하지 않는다. 실제 경계값은 모델별 구조 JSON에 기록한다.
- 트리별 native missing을 활용하고, 선형·MLP·forest는 학습 구간에서 적합한 중앙값 및 결측 표시를 사용한다.
- 태양 위치 및 Haurwitz clear-sky와 구름 보정값은 관측값이 아닌 물리 근사 특성이다.
- 학습과 주간 지표는 구간 중앙시각의 태양고도 >0°를 사용한다. 추론은 태양고도 <-6°에서 0으로 출력한다.
  원시 발전 실측을 야간 0으로 덮어쓰지 않는다.
- 공급처 원시 발전량 단위는 독립 검증되지 않았다. 발전소별 원시 단위를 보존하고, 발전소별
  2025년 이전 원시 발전량의 99백분위로 정규화한다. 이를 kWh, 설비용량 NMAE, 정확도 %로 표기하지 않는다.
- 현재 등록 좌표를 과거에도 적용하므로 과거 설비·좌표 이력 및 site_representative의 한계가 남는다.

## 학습/검증 구간

| 용도 | KST 대상 기간 |
|---|---|
| 초기 학습·정답 스케일 적합 | 2022-01-01~2024-12-29 (48시간 경계 제외) |
| 개별 모델 하이퍼파라미터 선택 | 2025-01-01~2025-03-31 |
| 3분기 expanding-window OOF | 2025-04-01~2025-12-31 |
| 최종 구조·게이트 temperature 선택 | 2026-01-01~2026-06-30 |
| 손대지 않은 최종 평가 | 2026-07-01~2026-10-31 |
| 평가 후 최종 전문가 재학습 | 2022-01-01~2026-10-31 |

OOF 및 holdout 학습 경계에는 48시간 embargo를 둔다. 달력 시각 기준으로 모든 발전소에 같은 경계를 적용한다.
하이퍼파라미터 탐색은 seed가 고정된 표본으로 수행하고, 선택한 boosted 모델과 Ridge는 적합 시점의
전체 주간 학습자료로 다시 학습한다. Forest·ExtraTrees·MLP는 기본 최대 220,000행의 결정론적 표본을 사용한다.
전문가별 실제 사용 표본 수·기간은 `fit_log.json`에 남긴다.
성능 향상이나 전 알고리즘 중 전역 최적성을 보장하지 않으며 같은 시험 자료의 기준모델과 비교한다.

## 실행과 결과

실제 서비스 저장소는 `C:/Users/jgm20/Solar_Believer`이다. DB 환경 설정은 그 저장소의 `.env`를 사용한다.
본 학습기는 원본 DB에 쓰지 않으며 서비스 배포·활성 모델 변경을 수행하지 않는다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-models.txt
.venv/Scripts/python.exe -m scripts.train_solar_jma --output artifacts/jma_20261031 --trials 4
.venv/Scripts/python.exe -m scripts.solar_figures
.venv/Scripts/python.exe -m pytest scripts/tests/test_solar_models.py -q
```

학습 중 상태는 `artifacts/jma_20261031/progress.json`, 이어받기 파일은 `checkpoints/`에 저장된다.
이어받기는 같은 코드·스냅샷·설정에서만 사용하며, 다른 실험에는 새 `--output` 경로를 지정한다.

CPU·메모리에 여유가 있으면 별도 터미널에서 동일 설정으로 `python -m scripts.pretrain_solar_experts`를
실행하여 서로 독립인 일부 OOF/선택 구간 체크포인트를 미리 계산할 수 있다. 기본 실행은 각각 6스레드이며
함께 실행하면 최대 12스레드다. 이 보조 경로도 시험 기간 정답을 학습하지 않는다. 보조 경로가 끝난 뒤
`solar_figures`를 실행하면 두 경로의 적합 이력을 병합하여 발표용 기록에 저장한다.
최종 단계는 `python -m scripts.pretrain_solar_final`로 일부 독립 적합을 병렬 계산할 수 있다.
시험용 적합은 `stack_selection.json` 생성 이후, 전체 기간 적합은 `evaluation.json` 생성 이후에만 시작한다.
각 경로의 실제 사용 여부와 선행 조건은 실행 기록 JSON에 남긴다.

학습 완료 후 최종 파일은 `artifacts/jma_20261031/Ver1.joblib`, `Ver2.joblib`이다.
원본 스냅샷·학습 캐시·바이너리는 Git에서 제외한다. Git에는 코드와 `docs/reports/jma_20261031/`의
발표용 구조·모델별 변수·튜닝 이력·검증 결과·발전소별 오차·조건별 비중·산출물 해시를 저장한다.
`PRESENTATION_NOTES.md`에는 Mermaid 구조도와 비교표가 자동 생성된다.
`solar_figures`는 시험 성능 비교, 주간 평균 비중, 운량별 비중 그림과 동일 날짜를 묶어 재표본한
일별 block bootstrap 불확실성 구간을 만든다. 수치는 과거 시험의 오차이며 미래 정확도 보장이 아니다.

```python
import joblib
model = joblib.load("artifacts/jma_20261031/Ver1.joblib")
# frame: scope_id, location_id, latitude, longitude, UTC target_start,
# jma1_<variable>, jma2_<variable>. 원시 정답 발전량은 추론에 필요하지 않다.
prediction, weights = model.predict(frame)
```

DB 예보만 조회하여 최종 모델의 예측값과 각 전문가 비중을 CSV로 출력할 수도 있다.
이 경로는 발전량 실측을 조회하지 않는다. 날짜에 해당하는 JMA 고정 lead 예보가 DB에 있어야 한다.

```powershell
.venv/Scripts/python.exe -m scripts.predict_solar_jma --date 2026-11-03
```

전체 기간으로 재학습한 최종 모델과 재학습 전 평가 모델을 구분한다.
평가 지표는 평가 당시의 과거 전용 모델에서 산출하며, 전체 기간으로 재학습한 joblib을 같은 시험 구간에
다시 넣어 얻은 수치를 독립 시험 성능으로 보고하지 않는다.
