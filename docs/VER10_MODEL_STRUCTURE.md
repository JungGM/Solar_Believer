# 최종 모델 구조 설명

아래는 새 비교 실험의 공통 구조다. 실제 채택 모델 수·폭·층·비중·출력 상한은 완료 후 `reports/jma_gfs_latest_v10/fitted_architecture.json`을 기준으로 한다.

```mermaid
flowchart TD
    A["JMA·GFS 24/48시간 고정 리드 예보"] --> C["기상·태양 위치·과거 발전 이력 특성"]
    B["최소 96시간 전 발전 실측"] --> C
    A --> D["이전 24시간 예보 문맥"]
    B --> E["119~96시간 전 24시간 발전 이력"]
    C --> F["채택된 머신러닝 전문가"]
    C --> G["채택된 딥러닝 전문가"]
    D --> G
    E --> G
    F --> H["같은 원천 단위의 개별 발전량 예측"]
    G --> H
    I["과거순 OOF 예측·오차"] --> J["Greedy 후보 선별"]
    H --> J
    J --> K["발전소·구름 조건별 LAD 비중표"]
    I --> K
    K --> L["비음수·합 1의 가중 예측량"]
    L --> M["선택된 과거 p99 상한·태양 야간 0 처리"]
    M --> N["최종 발전량 예측"]
```

Ver10_1은 딥러닝 경로만, Ver10_2는 머신러닝 경로만 사용하고 Ver10_3은 두 경로를 함께 비교한다. 후보 계열은 Transformer·GRU·TCN·MLP·ResNet 및 LightGBM·XGBoost·CatBoost·ExtraTrees·RandomForest·HistGradientBoosting이다. 트리 예측을 Transformer 입력으로 넣는 직렬 구조가 아니다. 서로 다른 개별 학습기가 발전소별 동일한 원천 단위로 출력한 뒤 결합한다.

실행 시에는 현재 실측이나 현재 오차를 알지 못한다. 현재의 발전소·예보 구름 조건으로 과거 OOF에서 학습한 비중표를 조회한다. 과거 표본이 적으면 발전소 공통·전체 공통 비중으로 축소한다. 현재 실측을 보고 과대·과소 여부를 골라내는 구조가 아니다.

계산상 attention과 조건별 비중은 서로 다르다. Transformer 내부 attention을 최종 전문가 비중이라고 설명하지 않는다. 발표에 표시할 결합 비중은 실제 `final_artifact_weight_profiles.json`의 예보 조건별 예시와 `fitted_architecture.json`의 비중표를 사용한다.

출력 상한을 선택하면 가중합 이후 과거 발전 이력에 따른 제한을 적용한다. 원래 가중합과 적용 여부를 `pre_ceiling_prediction_raw`, `history_ceiling_applied`로 추적한다. 상한은 인증된 설비용량이 아니며, 미지의 과거 스케일을 임의의 0으로 대체하지 않는다.

평가 정답으로 현재 비중을 골라내는 oracle, 학습에 쓴 행의 예측 정확도, 재학습 후 과거 재현을 사전 발행 실적으로 사용하는 방법은 성능 근거로 삼지 않는다. 실제 결과는 공통 평가 WAPE·발전소별 MAE/RMSE와 함께 기록한다.
