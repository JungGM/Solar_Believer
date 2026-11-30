# 웹 연결용 최종 모델

이번 재학습의 최종 산출물: **Ver3_1, Ver3_2**.

같은 전문가 구성의 두 결합 방식이다. 과거 artifacts/jma_20261031의 Ver1/Ver2는 별도 구버전이다.

```python
import joblib
model = joblib.load(r"C:\Users\jgm20\Solar_Believer\artifacts\jma_gfs_macro_v3/Ver3_1.joblib")
values, effective_weights = model.predict(forecast_frame)
```

실행 환경: 이 저장소의 scripts 패키지와 requirements-models.txt가 설치된 Python 환경.
CLI 예: .venv/Scripts/python.exe -m scripts.predict_solar_jma --models artifacts\jma_gfs_macro_v3 --version Ver3_1 --date 2026-11-03
입력 스키마·시간 결합은 scripts/predict_solar_jma.py의 계열별 forecast builder를 따른다.
실제 발전량 입력 없이 JMA + GFS 예보와 발전소 메타데이터로 추론한다.
학습하지 않은 발전소와 이상 자료로 제외된 발전소는 예외로 거부한다.
values.prediction_raw가 최종 출력이며 원시 발전량과 같은 발전소별 단위를 사용한다.
values.additive_correction_raw는 절삭 전 가산 보정량이다. effective_weights는 합 1의 실제 전문가 계수다.
비중만 변경하면 기존 모델과 다른 모델이 되므로 기존 검증 수치를 그대로 재사용하지 않는다.

입출력 실행 검증: final_artifact_weight_profiles.json. 학습 전 행 사용 확인: verification.json.
정확도는 evaluation.json을 사용한다. 6% 미만 충족 여부는 acceptance로 명시한다.
최종 바이너리·구조·비중의 공유 DB 등록 결과는 db_registration.json을 확인한다. 기본 모델 활성화는 변경하지 않는다.

다른 PC 복원과 DB 저장 구조: [DB 모델 저장 안내](../../MODEL_DATABASE_STORAGE.md).
운영에서는 실제 입수된 예보 시각과 시간 구간을 입력 계약에 맞추며, historical_fixed_lead 조회와 구분한다.
