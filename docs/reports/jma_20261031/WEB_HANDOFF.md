# 웹 연결용 모델 인계

최종 학습 완료: **Ver1, Ver2 두 개**. 검증 전에 선정한 권장 모델은 **Ver2**.
학습 범위: 2022-01-01~2026-10-31 KST. 각 파일 안에 전문가 8개와 해당 버전의 동적 비선형 스태킹이 함께 들어 있다.

## 파일 위치

- 실제 서비스 저장소: `C:/Users/jgm20/Solar_Believer`
- Ver1: `C:/Users/jgm20/Solar_Believer/artifacts/jma_20261031/Ver1.joblib`
- Ver2: `C:/Users/jgm20/Solar_Believer/artifacts/jma_20261031/Ver2.joblib`
- 해시·크기: 이 폴더의 `Ver1_artifact.json`, `Ver2_artifact.json`
- 94개 발전소 × 24시간 출력 검증: `artifacts/jma_20261031/predictions/2026-11-03_Ver1.csv`, `2026-11-03_Ver2.csv`
- 필수 의존성: 저장소 루트 `requirements-models.txt`

## 호출 계약

```python
import joblib

model = joblib.load("artifacts/jma_20261031/Ver2.joblib")
predictions, weights = model.predict(frame)
```

입력 frame에는 `scope_id`, `location_id`, `latitude`, `longitude`, UTC `target_start`와
`jma1_<변수>`, `jma2_<변수>`가 필요하다. 변수 목록은 `scripts/solar_dataset.py`의 `WEATHER`.
발전량 실측은 추론 입력에 필요하지 않다. 출력은 `prediction_raw`, `model_version`과 전문가별 비중이다.
원시 발전량 단위는 공급처별로 미검증 상태이므로 웹의 kWh 표시 정책과 별도로 단위 계약을 정해야 한다.

DB 예보 입력부터 CSV 출력까지 구현된 진입점:

```powershell
.venv/Scripts/python.exe -m scripts.predict_solar_jma --date 2026-11-03 --version Ver2
```

기존 API 컨테이너는 `/artifacts`라는 named volume을 사용한다. 웹 연동 채팅에서는 위 호스트 산출물을
서비스에서 읽을 수 있는 위치에 배치하고 모델 로딩·버전 선택·추론 결과 저장을 연결하면 된다.
실험 스냅샷은 공유 PostgreSQL에서 추출했으며 이후 추가된 자료는 다음 학습에서 반영한다.

## 성능과 설명 자료

- 독립 시험: 2026-07-01~2026-10-31, 실제 시험 정답이 있는 발전소 54개.
- Ver2 주간 정규화 MAE: 0.115964. 계절 기준모델 대비 26.5%, 최상위 개별 모델 대비 5.8% 오차 감소.
- 정규화는 발전소별 초기 학습구간 원시 발전량의 99백분위다. 설비용량 NMAE나 정확도 %가 아니다.
- `PRESENTATION_NOTES.md`: 발표용 구조도·비교표·비중·그림.
- `architecture.json`: 모델별 실제 입력 변수·전처리·파라미터·게이트 구조.
- `evaluation.json`: 재학습 전 독립 시험 결과와 조건별 비중.
- `final_artifact_weight_profiles.json`: 최종 재학습 파일에 11월 3일 예보를 넣어 얻은 실제 비중 예시.

자료는 JMA 고정 24/48시간 전 예보의 과거 모의 검증이다. 실제 발표·입수 시각이 검증된
하나의 전일 발표본 기반 운영 예측과 구분한다. 웹의 예측 기준시각 정책도 이 계약에 맞춰야 한다.
