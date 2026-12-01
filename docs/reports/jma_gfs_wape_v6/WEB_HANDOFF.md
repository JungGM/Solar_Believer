# 웹 연결용 최종 모델

이번 재학습의 최종 산출물: **Ver6_1, Ver6_2, Ver6_3**.

같은 전문가 구성의 3개 결합 방식이다. 과거 artifacts/jma_20261031의 Ver1/Ver2는 별도 구버전이다.

```python
import joblib
model = joblib.load(r"C:\Users\jgm20\Solar_Believer\artifacts\jma_gfs_wape_v6/Ver6_1.joblib")
values, effective_weights = model.predict(forecast_frame)
```

실행 환경: 이 저장소의 scripts 패키지와 requirements-models.txt가 설치된 Python 환경.
CLI 예: .venv/Scripts/python.exe -m scripts.predict_solar_jma --models artifacts\jma_gfs_wape_v6 --version Ver6_1 --date 2026-11-03
입력 스키마·시간 결합은 scripts/predict_solar_jma.py의 계열별 forecast builder를 따른다.
현재 목표 실측은 사용하지 않는다. 96시간 이상 오래된 발전 이력이 필요하며 기본 추론은 예측 원점 이전에 수집된 DB 실적을 조회한다. 과거 모의 검증은 명시적 동결 이력을 공급한다.
학습하지 않은 발전소와 이상 자료로 제외된 발전소는 예외로 거부한다.
values.prediction_raw가 최종 출력이며 원시 발전량과 같은 발전소별 단위를 사용한다.
values.additive_correction_raw는 절삭 전 가산 보정량이다. effective_weights는 합 1의 실제 전문가 계수다.
비중만 변경하면 기존 모델과 다른 모델이 되므로 기존 검증 수치를 그대로 재사용하지 않는다.

입출력 실행 검증: final_artifact_weight_profiles.json. 학습 전 행 사용 확인: verification.json.
정확도는 evaluation.json을 사용한다. 목표 WAPE 10% 미만 판정과 용량 지표를 구분한다.
실제 DB 바이너리·구조 저장은 별도 등록 단계이며 db_registration.json을 확인한다. 기본 모델 활성화는 변경하지 않는다.
다른 PC의 복원·입력 계약: [DB 모델 저장 안내](../../MODEL_DATABASE_STORAGE.md).
과거 historical_fixed_lead 조회와 실제 운영 예보의 입수시각을 구분해 연결한다.

## Ver6 웹 실행 연결 조건

예보 수집기의 계열 판정에 Ver6_를 추가해 JMA와 GFS를 모두 공급한다. 발전 이력과 당시 입수 시각도 실행 입력으로 동결·해시 기록해야 재실행을 검증할 수 있다.
기본 model.predict(frame)는 DB에서 예측 원점 전에 수집된 자체 발전 이력을 조회한다. 과거 일괄 수입 자료만으로 운영 가용성을 충족했다고 보지 않는다.
명시적 history를 전달하면 generation_raw는 그 이력 프레임에만 포함한다. 목표 예보 프레임에는 현재 실측을 넣지 않는다.
수동 고정 비중 추론은 JMA 전용 feature_frame 경로를 그대로 사용하면 안 된다. solar_history_models.add_history로 같은 이력 특성을 구성하고 별도 성능을 평가한다.
기존 예측 실험의 Ver3_/Ver4_ 판정과 예보 전용 입력 동결만으로는 이 계열의 연결 완료를 주장하지 않는다.
위 CLI는 DB에서 예측 원점 전에 입수된 발전 이력이 있어야 실행된다. 과거 2026-11-03 모의 재현은 scripts.solar_history_models.predict_with_frozen_training_history(model, forecast_frame, artifact_directory)를 사용한다. 과거 모의 입력과 실제 당시 입수된 운영 입력을 구분한다.
