# Transformer 참고 자료와 실제 적용 범위

| 자료 | 확인한 범위 | 이번 적용 |
|---|---|---|
| [PatchTST, ICLR 2023](https://arxiv.org/html/2211.14730v2) | 원문 HTML의 구조·설정·구현·ablation, [공식 저장소](https://github.com/yuqinie98/PatchTST) | 시간 패치·다중 헤드 attention·GELU·잔차 연결·dropout. 채널 혼합 단일 시점 회귀로 변형했으므로 원문 그대로의 재현은 아님 |
| [Attention Is All You Need](https://arxiv.org/abs/1706.03762) | 원문 초록 | attention 원리 참고. 복소수·RoPE를 필수로 가정하지 않음 |
| [Temporal Fusion Transformers](https://arxiv.org/abs/1912.09363) | 원문 초록 | 정적 입력·예보·과거 관측의 역할 구분 참고. TFT 전체 구조나 변수 선택 게이트를 구현했다고 주장하지 않음 |
| [SN-Transformer-BiMixer, 2025](https://www.mdpi.com/1996-1073/18/16/4406) | 공개 원문: 누락 실시간 발전량 문제, 유사일·Transformer 보정·다중 규모 결합 절 | 최근 측정 누락을 명시적으로 다루고 과거 곡선·예보를 함께 쓰는 방향 참고. Siamese 검색·BiMixer는 구현하지 않음 |
| [Operational day-ahead photovoltaic power forecasting based on transformer variant](https://doi.org/10.1016/j.apenergy.2024.123825) | 검색 결과에 노출된 출판사 설명. 원문 열기 실패 | 패치·기상예보·태양 위치를 결합하는 관련 연구로만 기록. PTFNet 구현·성능 재현은 주장하지 않음 |
| [Multi-step photovoltaic power forecasting using transformer and recurrent neural networks](https://doi.org/10.1016/j.rser.2024.114479) | 검색 결과의 출판사 설명. 원문 열기 실패 | 과거 발전량·예보·태양 기하를 사용하는 관련 연구로만 기록. PVTransNet을 구현했다고 주장하지 않음 |

PatchTST 원문은 채널 독립성을 주요 설계로 다루고 채널 혼합 ablation도 비교한다. 현재 모델은 서로 다른 종류의 기상과 발전 이력 채널을 패치 내부에서 혼합한다. 따라서 파일명은 `PatchSolarNetwork`, 발표 명칭은 ‘패치 Transformer’로 사용한다. 본 모델은 태양광 한 시간 구간의 원천 단위 발전량 예측이며, 원논문의 장기 다변량 시계열 점수와 비교하지 않는다.

SN-Transformer-BiMixer의 유사일 접근은 최근 발전량 누락 문제와 관련성이 있지만, 논문의 데이터 해상도·일사량 가용성·입수 조건이 우리 자료와 다르다. 논문에서 보고한 상대 RMSE 개선을 우리 WAPE 성능으로 인용하지 않는다. 어떤 논문도 본 DB에서 WAPE 1%·6%·10% 달성을 보장하는 근거로 사용하지 않는다.

실제 구현 설정과 숫자는 `VER10_FEEDBACK_DESIGN.md`, `reports/jma_gfs_latest_v10/patch_protocol.json`, 완료 후 `fitted_architecture.json` 및 `evaluation.json`을 따른다.
