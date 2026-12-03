# Ver9: AMD GPU에서 학습하는 새 딥러닝 전문가

기존 예보 3시점 GRU만으로 딥러닝의 가능성을 판단하지 않는다. 전체 기상·태양·과거 발전 특성과 다중 시간 간격의 시퀀스를 결합하는 GRU·TCN·단일 헤드 attention encoder를 새로 비교한다. 기존 모델의 예측값은 이 전문가의 입력이 아니다.

## 실제 구조

- 시퀀스 7시점: 240/168/120/96시간 전 같은 시각의 발전량 이력 4개와, 과거 3/1/0시간의 GFS 예보 문맥 3개. 간격·값의 결측 여부를 별도 채널로 제공한다. 24시간 연속 예보 궤적 모델을 재현했다고 부르지 않는다.
- GRU: 은닉 64, 수동으로 구현한 표준 reset/update/candidate 게이트. DirectML에서 지원되는 기본 연산을 사용한다.
- TCN: 채널 64, kernel 3, dilation 1/2/4의 causal convolution 3층.
- Transformer 계열: 폭 64, 단일 attention head, 위치 embedding, attention/FFN·LayerNorm 1블록. 모든 토큰은 예측 시점에 사용할 수 있는 과거 정보다.
- 공통 정적 경로: 모든 가용 수치 기상·태양·이력·물리 교호항, 학습 구간의 평균/표준편차와 결측 마스크, 발전소 embedding 12. 정적 경로와 시퀀스 경로를 합쳐 비음수 발전량을 출력한다.

주요 행렬·합성곱·attention·역전파는 AMD Radeon RX 5500의 DirectML 장치에서 실행한다. GPU에서 작은 학습 문제의 손실 감소를 각각 검증했다. 최적화는 참조 PyTorch AdamW와 수치 비교한 기본 연산 구현을 사용하여 DirectML의 lerp CPU fallback을 피한다. 합성 자료 장치 검증 수치는 발전량 예측 정확도가 아니다.

## 데이터·검증 계약

기존과 같은 정상 발전소 88개·2,110,450행, 최종 학습 범위 2022-01-01~2026-10-31이다. 주 평가 기간·발전소 자격·WAPE/MAE/RMSE 정의를 유지한다. 과거 실적은 최소 96시간 전 자료이며 당시 실제 입수 가능성은 미인증이다.

후보는 2025년 네 분기에 대해 각 분기 시작 96시간 이전 자료로 학습한다. 후보 탐색에서는 발전소 균등 최대 100,000행·20 epoch를 사용한다. 이때 정규화 및 발전소 크기는 해당 과거 학습 구간에서만 계산한다. 2025년 WAPE 35% 이하인 후보 중 상위 최대 2개만 후속 CV와 최종 학습 대상으로 삼는다. 모두 미달하면 최종 배포 후보에서 폐기하며 결과만 기록한다.

선택된 후보의 2024~2026-10월 OOF를 만들고 기존 2026년 공통 평가로 비교한다. 최종 학습은 2,110,450행 전부를 6회 학습하며 실제 사용 행 수·epoch·학습 손실을 기록한다. 탐색 20 epoch와 최종 6 epoch는 표본 수가 다른 계산 예산 정책이다. 전체 최종 자료를 표본으로 줄였다고 표시하지 않는다. 정규화 통계는 과거 발전소 균등 최대 50,000행으로 추정하며 이와 네트워크 전체 행 학습을 구분한다.

학습 손실은 발전소별 크기로 정규화된 가중 절대오차이며 그 값을 WAPE 퍼센트라고 발표하지 않는다. 2026년 및 11월은 기존 개발에서 본 기간의 재평가이며 새 블라인드 시험이 아니다.

## 환경과 이식

기존 CPU 학습/서빙 환경을 변경하지 않는다. 별도 DirectML 환경은 Python 3.12, torch-directml 0.2.5.dev240914, PyTorch 2.4.1, NumPy 1.26.4이다. PyTorch 버전에 `+cpu`가 붙어 있어도 GPU 실행은 CUDA 대신 `privateuseone:1` DirectML 장치를 사용한다. 실제 파라미터 장치·손실 감소·GPU 학습 후 CPU 재생을 확인한다.

가중치는 DirectML 장치 객체 대신 NumPy 배열로 저장한다. 추론에는 기존 CPU PyTorch 환경을 사용할 수 있으며, 파일 재로딩·부분 배치 일관성·비음수 출력·공통 평가 행을 별도로 검증한다.

공식 환경 참고: [Microsoft DirectML 안내](https://learn.microsoft.com/en-us/windows/ai/directml/gpu-pytorch-windows), [지원 Python 범위와 패키지](https://github.com/microsoft/DirectML/blob/master/PyTorch/README.md), [배포 패키지](https://pypi.org/project/torch-directml/).
