# GPU·CPU 학습 병행

2026-12-06. 발전소별 CPU 모델 228개와 기본 GPU 후보 5개가 완료된 뒤, 대용량 LightGBM이 GPU를 사용하는 동안 CPU HistGradientBoosting 비교를 먼저 시작했다. 기존 입력 동결본·학습 기간·후보 설정·평가 행 수는 바꾸지 않았다.

시작 조건은 감독 프로세스의 실행 상태가 GPU 트리 단계이고 사용 가능한 시스템 메모리가 12GiB 이상인 경우이다. 시작 당시 약 14.5GiB가 비어 있었다. 실행기 `scripts.start_solar_parallel_hgb`는 창을 띄우지 않고 작업을 시작하며 터미널 정리에서 분리했다. 실제 PID·로그 위치는 `artifacts/jma_gfs_latest_v10/histogram_parallel_launch.json`을 따른다. 이후 HistGradientBoosting 완료와 추론 검증을 확인하고 CPU 안정화 신경망을 선행 학습했다. 해당 실행 조건과 사용 장치 기록은 `STABLE_CPU_PARALLEL.md`를 따른다.

두 실행기가 동시에 HistGradientBoosting 단계를 시작해도 `hgb_refined/training.lock`의 운영체제 잠금을 얻은 한 프로세스만 적합한다. 다른 프로세스는 기다린 뒤 동일 소스·동일 학습 행 수의 완료 여부를 재확인하고 중복 적합을 건너뛴다. 잠금 소유 프로세스가 종료되면 운영체제가 잠금을 해제한다. 잠금 파일의 존재나 오래된 PID만으로 소유 여부를 판단하지 않는다.

별도 자식 프로세스를 사용해 동시 진입 차단과 종료 후 해제를 검증했고, 동일 완료 묶음의 재적합 방지 검사까지 2개를 통과했다. 중단 요청 시 기존 감독 프로세스뿐 아니라 위 병행 실행 영수증의 실제 자식 작업도 확인해야 한다. 감독 프로세스가 뒤에 HistGradientBoosting 단계에 도달하면 완료 파일을 사용하거나 잠금 해제까지 기다리므로 CPU 학습을 마친 다음 딥러닝으로 넘어간다.

재부팅 이후 자동 실행되는 서비스로 등록하지 않았다. Windows 재부팅은 별도의 복구가 필요하다. 병행 실행 로그는 현재 run 폴더의 `histogram_parallel.out.log`와 `histogram_parallel.err.log`에 저장한다.
