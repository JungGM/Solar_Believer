# 추가 연구 검토와 실제 적용 범위

원문/공개 초록에서 확인한 범위만 기록한다. 다른 데이터·예측 시간·평가지표의 수치를 우리 발전소 WAPE 목표와 동일시하지 않는다.

| 자료 | 확인 범위 | 적용/비교한 내용 | 적용하지 않은 내용 |
|---|---|---|---|
| [Physics-informed voting ensemble](https://link.springer.com/article/10.1186/s42162-025-00604-7) | 본문 | 태양·일사·구름·온도·풍속의 물리적 교호항, 서로 다른 부스팅 모델 | 미래를 포함할 수 있는 backward-fill과 현재 시점 발전량 이동평균, 논문 R²를 WAPE로 표시하는 해석 |
| [Distributional and quantile regression post-processing](https://publikationen.bibliothek.kit.edu/1000190453/174876058) | 대학 저장소 PDF 본문 일부·초록 | NWP에서 전달되는 체계적 편향에 대한 별도 오차 학습, 비선형/분위수 비교 | 완전한 NWP 확률 앙상블이 없는 상태에서 EMOS·QRNN을 그대로 재현했다고 주장하는 것. 논문의 CRPS 개선을 우리 WAPE 개선으로 전용하지 않음 |
| [Weather-regime-conditioned evaluation](https://www.mdpi.com/1996-1073/19/22/5404) | 본문 | 조건별 오차·편향 평가와 전체 점수의 구분, 예측 당시 조건과 사후 실현 조건의 분리 | 실제 미래 구름 변화/발전 변화로 모델을 선택하거나 특정 기상 조건의 효과가 모든 지역에서 동일하다고 가정하는 것 |
| [Two-level stacking-RFR, multi-site validation](https://www.sciencedirect.com/science/article/pii/S0378778826009242) | 공개 초록, 전문 접근 실패 | 알고리즘/입력별 전문가, 예측 불일치를 활용하는 비선형 메타 비교의 설계 근거 | 원문 전체 재현 또는 논문 성능을 달성했다고 표시하는 것 |
| [Day-ahead PV with ML and statistical post-processing](https://www.sciencedirect.com/science/article/pii/S0306261920305353) | 공개 초록, 전문 접근 실패 | 직접 예측과 별도 편향 보정을 분리해 비교 | 동일 설비 파라미터나 동일한 예보 편향 보정 계수를 확보했다고 가정하는 것 |
| [Stacked deterministic/stochastic PV ensemble](https://www.sciencedirect.com/science/article/pii/S1568494623007998) | 공개 초록, 전문 접근 실패 | 기상 물리와 과거 발전 통계 특성의 결합, OOF 기반 스태킹 | 현재 실측을 예측 입력으로 사용하는 것 |
| [DEST-GNN multi-site PV](https://www.sciencedirect.com/science/article/pii/S0306261924021275) | 공개 초록, 전문 접근 실패 | 지역과 발전소 간 상관성을 함께 보는 비교 실험 | 초단기 실측 기반 GNN을 하루 전 예측으로 그대로 옮기거나 현재 구현을 GNN이라고 부르는 것 |
| [PV interval forecasting with DTW-PAM clustering](https://pubs.aip.org/aip/jrse/article-abstract/18/5/053502/3404791/Probabilistic-forecasting-of-photovoltaic-power) | 공개 초록 | 모양·기상 조건별 전문화와 분위수 방향을 함께 비교하는 설계 검토 | 미래의 실제 하루 발전 곡선으로 그날의 전문 모델을 고르는 것, TCN/DTW-PAM을 구현했다고 주장하는 것 |

현재 구현/실제 학습 여부와 결과의 권위 있는 기록은 각 버전의 실행 프로토콜·학습 체크포인트·평가 보고서다. 참고자료가 있다는 사실만으로 해당 방법을 학습 완료했다고 표시하지 않는다.
