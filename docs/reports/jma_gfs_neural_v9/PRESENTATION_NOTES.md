# 발표용 딥러닝 결합 구조

```mermaid
flowchart LR
A["전체 기상·태양·과거 발전 상태"] --> B["정적 특성 + 발전소 embedding"]
C["96~240시간 전 발전 이력 + 과거 3/1/0h 예보 문맥"] --> D["GRU / TCN / attention 후보 비교"]
B --> E["선택된 새 딥러닝 직접 전문가"]
D --> E
E --> F["Ver9_1: 딥러닝 전문가 조건별 결합"]
E --> G["Ver9_2: 딥러닝 + Ver8 직접 전문가 풀 결합"]
```

실제 선택된 구조·폭·파라미터 수·입력과 비중은 fitted_architecture.json에 기록한다.
GPU 학습 후 NumPy 가중치로 저장하고 CPU 추론을 검증한다. 불균일 7시점 구조이며 24시간 연속 궤적이라고 발표하지 않는다.
정확도는 RESULTS.md와 evaluation.json의 실제 WAPE/MAE/RMSE로 표시한다. 학습 손실을 오차율이라고 표시하지 않는다.
