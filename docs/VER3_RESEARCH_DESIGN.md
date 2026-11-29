# Ver3 연구 근거와 실행 설계

2026-11-30 갱신. Ver1 바이너리는 보존한다. Ver2는 JMA 계열, Ver3는 JMA+GFS 계열이다.
이 문서는 구현·실험 계획이며 모델 학습 완료나 성능 향상을 주장하는 결과 보고서가 아니다.

## 사용자 지시에 따른 평가 변경

최종 학습은 2022-01-01~2026-10-31 정상 관측 전 행이다. 신규·단기 이력도 학습에 사용한다.
주 성능평가는 각 검증 시작 **48시간 전까지 하루 18시간 이상 관측된 날이 90일 이상**인 발전소만 대상으로 한다.
단순한 최초~최종 날짜 차이가 아니라 실제 관측 일수를 센다. 미래 자료나 모델 오차로 자격을 정하지 않는다.
`evaluation_cohort.json`에 분기별 대상과 제외 사유를 저장한다. 신규·단기 이력의 오차를 주 지표에 섞지 않는다.
이는 앞서 전체 정상 발전소를 평가하던 방침을 사용자의 최신 지시에 따라 변경한 것이다.

WAPE는 발전소별 실제 발전량 합 대비 절대오차 합이며 발전소끼리는 동일 비중이다.
용량 NMAE와 분모가 다르므로 논문의 6~8%와 같은 수치로 취급하지 않는다.
추가 CPR 논문 식 (6)은 실제값의 최대−최소 범위를 분모로 둔다. 이는 설비용량 정규화와도 다르다.
논문의 NMAE라는 이름만 보고 같은 정의로 간주하지 않으며, 아래 용량 지표는 KPX 산식을 참고한 별도 기준이다.
목표 비교용 용량 NMAE는 `abs(pred-actual)/(capacity*interval)`의 평균을 발전소별로 계산하고
발전소에 동일 비중을 부여한다. 이용률 10% 이상 시간의 값과 전체 시간의 값을 구분한다.
용량과 실측 단위가 함께 검증되지 않으면 전체 목표 판정은 산출 불가다. 검증 실제값의 최댓값이나
학습 p99를 설비용량으로 대체하지 않는다. 기존 WAPE는 모델 탐색의 대리 지표로 남긴다.

수집 자원 목록의 정상 88개 중 원시 용량 값은 27개에 있다. 발전기 관리 테이블까지 대조하면
서로 겹치는 4개를 제외하고 총 39개에 용량 값이 있고 49개에는 없다.
검증된 단위·용량 계약은 0개다. UI의 kWh 표시 선택은 원천 단위 검증의 근거가 아니다.
예보는 historical_fixed_lead 24/48시간 자료이므로 두 공인 제출시각의 정산 성능을 인증하는 평가도 아니다.
공식 산식 참고: [KPX 제도 설명](https://kpx.or.kr/boardDownload.es?bid=0042&list_no=49223&seq=33377).

Ver2의 기존 2023 HPO는 이전 전체 발전소 WAPE 목적의 탐색 결과로 보존·재사용한다.
새 기준으로 Ver2 스태킹 조합을 다시 선택하고 평가한다. Ver3의 JMA 비교군도 동일한 기존 탐색 결과를 쓴다.
Ver3 신규 후보 HPO와 결합 선택에는 새 90일 자격을 적용한다. 기존 200 trial을 새 목적의 재최적화로 표시하지 않는다.

## 참고자료 검토 기록

원문·초록 열람 수준과 실제 적용 범위를 구분한다. 아래 구현은 논문 전체의 재현이 아니다.
논문이 보고한 개선율을 현재 DB에서 달성한 값으로 인용하지 않는다.

| 자료 | 확인 범위 | 이번 적용 또는 검토 내용 |
|---|---|---|
| [특성 확장을 이용한 태양광 발전량 예측을 위한 딥러닝 모델, KIIT 2024](https://ki-it.com/xml/43443/43443.pdf) | 원문 | 기상 교호항과 병렬 가지. 제한된 2차 교호항 Ridge와 ANN+GRU 후보를 추가한다. 논문의 고차 다항식·BiLSTM 전체 구조를 재현한 것은 아니다. |
| [ANN/RNN 기반 태양광 발전량 예측에 관한 연구, CPR 2024](https://journal.kpvs.or.kr/articles/xml/bdeZ/) | 원문 HTML | 운량별 전문가와 ANN/RNN 결합. 4개 운량 구간+결측 구간의 모델, 정적 ANN과 예보 문맥 GRU를 비교한다. 논문의 NMAE와 WAPE는 구분한다. |
| [딥러닝 알고리즘을 이용한 태양광발전량 예측 모델에 대한 연구, 2023](https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART002931343) | KCI 초록 | 날씨 변화 조건에 따른 성능 차이를 확인하는 근거. 계절·운량·예보 간 불일치별 결과를 남긴다. 원문 전체 검토로 표시하지 않는다. |
| [A Cross-Learning Approach for Cold-Start Forecasting of Residential Photovoltaic Generation, 2022](https://pscc-central.epfl.ch/repo/papers/2022/13570.pdf) | 공개 초록·논문 설명 | 발전소 ID 없이 여러 발전소가 공통 기상 반응을 학습하는 후보. 설비·단위가 없는 완전 신규 발전소의 절대 발전량 전이를 달성했다고 주장하지 않는다. |
| [SolNet, 2024/2025](https://arxiv.org/html/2405.14472v3) | 원문 HTML | 데이터가 짧을 때 공통 표현을 활용하는 원리와 예보 입수시각의 중요성. 이번에는 DB 예보·실측만 사용하며 PVGIS 합성 사전학습은 적용하지 않는다. |
| [Machine Learning Models for Regional Photovoltaic Power Generation Forecasting with Limited Plant-Specific Data, 2024](https://www.mdpi.com/1996-1073/17/10/2346) | 원문 방법론 | 지역 단위 기상 정보를 활용하는 모델 비교. 단위가 다른 발전소의 원시 발전량을 합산하지 않고, 학습 구간의 발전소별 정규화를 공유한다. |
| [Distributed-regional photovoltaic power generation prediction with limited data, 2025](https://www.sciencedirect.com/science/article/pii/S0306261924024425) | 출판사 초록 | 희소 관측에 대한 기준 발전소 공유와 태양 물리 특성. 지역 공유 후보에 반영하되 논문의 autoregressive transfer 알고리즘 전체는 재현하지 않는다. |
| [Transfer learning strategies for solar power forecasting under data scarcity, 2022](https://www.nature.com/articles/s41598-022-18516-x) | 검색으로 확인된 출판사 초록; 원문 접근 제한 | 데이터 부족 상황의 전이학습 비교 근거. 현재 성능 개선의 증거로 사용하지 않는다. |
| [Feature Transfer and Rapid Adaptation for Few-Shot Solar Power Forecasting, 2023](https://www.mdpi.com/1996-1073/16/17/6211) | 원문 방법론 | 공통 표현과 발전소 적응을 분리하는 설계. 공통 기상 모델·지역 보정·개별 모델을 비교한다. Reptile 메타학습은 이번 구현에 포함하지 않는다. |
| [Model Selection, Adaptation, and Combination for Transfer Learning in Wind and Photovoltaic Power Forecasts, 2022](https://arxiv.org/abs/2204.13293) | 저자 공개 초록 | 전이 후보 선택과 여러 모델 결합을 함께 검증하는 근거. 최선 개별 모델·동적 결합·비선형 보정의 실제 성능을 비교한다. |
| [Benefits of physical and machine learning hybridization for photovoltaic power forecasting, 2022](https://doi.org/10.1016/j.rser.2022.112772) | 출판사 초록 확인, 원문 접근 제한 | 물리량과 기계학습 조합 검토. 일사/청천 비율, 산란 비율, 태양 위치, 온도 상호작용을 사용한다. 방위·경사 미확인 상태에서 정확한 POA 변환을 구현했다고 표시하지 않는다. |
| [Transfer Learning for Photovoltaic Power Forecasting Across Regions Using Large-Scale Datasets, IEEE Access 2025](https://ieeexplore.ieee.org/document/11086606/) | 출판사 검색 초록 | 지역 간 전이와 대상 이력 길이에 따른 적응 검토. 논문의 Transformer 사전학습을 수행한 것은 아니다. |
| [Local-global methods for generalised solar irradiance forecasting, 2024](https://link.springer.com/article/10.1007/s10489-024-05273-9) | 출판사 초록 | 공통 모델과 개별·지역 모델을 나란히 비교하는 근거. 일사량 예측의 성능을 발전량 성능으로 간주하지 않는다. |
| [Framework of Forecast Verification of Surface Solar Irradiance ... Gaussian Mixture Model, 2020](https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2020EA001260) | 출판사 초록 | 기상 조건별 검증의 필요성. 이번 운량 구간은 정해진 임계값이며 GMM을 적합했다고 표시하지 않는다. |
| [Review of photovoltaic power forecasting, 2016](https://doi.org/10.1016/j.solener.2016.06.069) | 출판사 초록·개요 | 예측 시간 범위·공간 범위·평가 조건의 비교 가능성을 확인한다. 단일 발전소와 지역 합계의 오차를 같은 결과로 취급하지 않는다. |
| [A benchmark of statistical regression methods ... part I: Deterministic forecast of hourly production, 2014](https://www.sciencedirect.com/science/article/abs/pii/S0038092X13005239) | 출판사 검색 초록·방법 개요 | 다음 날 시간별 발전량의 여러 회귀 방법을 동일 조건에서 비교한 근거. 이번 후보의 ExtraTrees는 RandomForest와 구분하며 해당 논문의 RandomForest 결과를 재현했다고 표시하지 않는다. |
| [A suite of metrics for assessing the performance of solar power forecasting, 2015](https://doi.org/10.1016/j.solener.2014.10.016) | 출판사 초록, 저자 공개 첫 페이지 | 오차 크기·편향·큰 변화의 성능을 구분하고 지표·시간 범위를 명시한다. 단일 백분율만으로 모든 운영 성능을 설명하지 않는다. |
| [Ensemble methods for wind and solar power forecasting—A state-of-the-art review, 2015](https://doi.org/10.1016/j.rser.2015.04.081) | 출판사 초록·개요 | 알고리즘·특성·조건의 다양성을 함께 검토한다. 개별 순위뿐 아니라 결합의 추가 기여와 상쇄를 실제 검증한다. |
| [Day-ahead forecasting of solar power output from photovoltaic plants in the American Southwest, 2016](https://www.sciencedirect.com/science/article/abs/pii/S0960148116300398) | 출판사 검색 초록·개요 | NWP 입력, 연도별 차이, 큰 오차, 근접 발전소의 공간 효과를 구분한다. 지역 합산의 평활화 효과를 개별 발전소 정확도 향상으로 단정하지 않는다. |
| [Daily prediction of solar power generation based on weather forecast information in Korea, 2017](https://doi.org/10.1049/iet-rpg.2016.0698) | 출판사 검색 초록 | 국내 예보 활용 예측의 참고. 이 논문의 일별 출력과 현재 시간별 출력은 평가 단위가 다르며 일별 성능을 시간별 성능으로 인용하지 않는다. |

위 20편은 확인 범위가 서로 다르다. 추가로 [GEFCom2014의 확률 앙상블 연구](https://doi.org/10.1016/j.ijforecast.2015.11.013)와
[다지역 Any-Quantile RNN 연구](https://arxiv.org/abs/2602.05660)의 초록도 검토했다.
두 연구의 확률 예측·분위수 기법은 현재 점 예측 모델에 구현하지 않았으며, 예측구간이나 확률 보정 성능을 달성했다고 표시하지 않는다.

사용자 제공 [Velog 글](https://velog.io/@cksdid5875/태양광-발전량-예측-모델)은 실습 참고로 확인했다.
시계열의 임의 분할이나 전체 자료의 정규화 결과를 검증에 재사용하는 방식은 채택하지 않는다.
[서울대 자료](https://s-space.snu.ac.kr/handle/10371/193495)는 JS 페이지로 내용이 확인되지 않았고,
[해줌 글](https://blog.naver.com/haezoom/50159634873)은 접근 제한으로 본문을 확인하지 못했다.
이 둘을 읽은 자료나 구현 근거로 표시하지 않는다.

## OIBC_4060ti에서 확인한 설계

[지역·개별 병행 구상](https://github.com/JungGM/OIBC_4060ti/blob/main/Ver1/docs/site_region_v6_plan.md),
[공유학습 계획](https://github.com/JungGM/OIBC_4060ti/blob/main/Ver1/docs/implementation_plan.md),
`Ver1/src/oibc_ver1/regional.py`, `newcomer.py`, `contexts.py`를 확인했다.
작은 지역, 범용·지역·개별 모델 구분, 결측을 실제 0으로 취급하지 않는 원리,
과거 이력·예보 조건으로 결합을 바꾸는 원리를 참고한다. 대회 데이터·체크포인트·점수는 복사하지 않는다.
이 저장소의 대회 정산식이나 자동 제출 지시는 현재 작업에 적용하지 않는다.

## 실제 Ver3 후보 구조

기존 JMA 비교군 12개 + GFS 기본 후보 7개 + 연구 확장 후보 5개 = 총 24개다.

| 후보 | 역할·입력 |
|---|---|
| 공통기상패턴_LightGBM | 발전소 ID를 제거하고 JMA/GFS 예보·좌표·태양 위치·과거 학습 상태의 공통 반응을 학습 |
| 인근지역공유_LightGBM | 거리 25/50/100km 후보. 군집 최대 직경을 제한해 연쇄적으로 먼 지역이 합쳐지는 일을 방지. 전역 모델과 지역 모델을 관측 지원량에 따라 축소 결합 |
| 운량상태전문_LightGBM | 예보 운량 20/50/80% 구간 및 결측 상태의 전문가. 충분한 발전소·행이 없는 상태는 전역 모델로 복귀 |
| 일사온도교호항_Ridge | 온도·습도·일사·구름·청천 일사량의 제한된 2차 교호항. 정규화와 결측 처리는 학습 자료에서만 적합 |
| 예보변화_ANN_GRU | 정적 예보의 ANN 가지 + 과거 3/1/0시간 GFS 예보 문맥의 GRU 가지. 불규칙 시간 간격을 채널로 명시. 실제 발전량을 추론 입력으로 요구하지 않음 |

공통·지역 모델은 발전소별 학습 p99로 출력 단위를 내부 정규화하고 자기 발전소 단위로 복원한다.
이 값은 설비용량이 아니다. 지역 회귀와 전역 회귀는 같은 정규화 기준을 사용한다.
위치만 가까우면 비슷한 발전 경향이라고 확정하지 않으며, 효과는 시간순 검증으로 판단한다.
지역 모델을 단독으로 보거나, 제외한 후보군과 비교해 실제 추가 기여를 남긴다.

새 후보 HPO는 2024년 사계절(마지막 이틀 제외)이고, 2025년에 조합·비중·상쇄·보정 강도를 고른다.
2024 OOF는 개발 데이터다. 2026년 비교는 이미 단위 보정 문제 진단에 사용했으므로 새로운 블라인드 시험으로 부르지 않는다.
11월 3~28일은 모델 고정 후 별도 평가하며 두 계열에 동일한 동결 실측을 쓴다.
각 최종 선택 전문가를 전 기간 전 행으로 재학습한다. Ver3_1/Ver3_2는 같은 구성의 서로 다른 결합 방식이다.
선택된 비중이 기준 단일 모델 100%이면 그대로 기록하고, 다중 결합이 개선됐다고 주장하지 않는다.

확장 모델은 구현·단위 검증 후 HPO/CV를 실행한다. 아직 실행하지 않은 연구 기법을 적용 완료로 표시하지 않는다.
