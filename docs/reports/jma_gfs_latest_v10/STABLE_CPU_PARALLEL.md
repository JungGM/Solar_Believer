# 안정화 신경망 선행 학습

2026-12-06. CPU HistGradientBoosting이 완료·재추론 검증을 통과한 뒤, GPU 대용량 LightGBM과 겹쳐 CPU 2스레드에서 안정화 MLP/ResNet의 8개 설정 탐색을 시작했다. GPU 대기 시간을 다른 계산 자원으로 겹쳐 전체 실험 시간을 줄이기 위한 배치다. 이전 GRU·TCN·MLP·ResNet은 실제 AMD DirectML로 학습했으며 후속 패치 Transformer도 GPU 단계로 유지한다.

모델 폭·학습률·학습 반복·2025년 사계절 탐색·2026년 공통 분기 검증·96시간 격리·최종 정상 2,050,474행 전량 적합 조건은 유지했다. 신경망 최적화 코드는 동일한 PortableAdamW를 사용한다. 새 안정화 출력층은 학습 시 선형, 추론 시 비음수 제한이다. CPU에서 학습했다는 사실은 각 최종 파일과 fold 영수증의 `training_device`, 프로토콜과 완료 표식의 `training_backend=cpu`로 저장한다. CPU 학습을 GPU 학습으로 표시하지 않는다.

CPU와 DirectML은 별도의 소스 서명을 사용하므로 미완료 탐색의 서로 다른 장치 캐시를 섞어 재개하지 않는다. `architectures_stable/training.lock`을 사용해 병행 작업과 주 실행기의 중복 진입을 막는다. 주 실행기는 같은 소스·동결본으로 완료된 CPU 묶음을 재사용하며 그 사용 장치를 바꾸지 않는다. 프로세스 잠금 및 두 장치 모드의 분기 분할·전체 행 적합·완료 후 재사용 검사 5개를 통과했다.

시작은 `scripts.start_solar_parallel_training --stage stable_cpu`로 수행했다. HistGradientBoosting 완료 표식과 GPU 단계의 실제 실행 상태, 사용 가능한 메모리 12GiB 이상 조건을 확인했다. 실제 실행 영수증은 `artifacts/jma_gfs_latest_v10/stable_cpu_parallel_launch.json`, 로그는 현재 run 폴더의 `stable_cpu_parallel.out.log`·`stable_cpu_parallel.err.log`다. 중단·재개 시 이 작업도 함께 확인한다.

신경망 백엔드 처리량은 `neural_backend_throughput_probe.json`에 별도 보존한다. 합성 입력·GPU의 기존 OpenCL 작업과 CPU 작업이 있는 조건에서 측정한 처리량이며, 발전량 예측 정확도나 독립적인 장치 성능 비교가 아니다. ResNet 폭 256은 이 측정에서도 DirectML이 빠르지만, 선행 CPU 학습으로 GPU를 기다리는 시간을 활용한다. 이 문서 작성 시 새 안정화 후보의 학습·최종 성능 검증은 진행 중이다.
