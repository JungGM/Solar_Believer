# 이 PC의 실제 GPU 학습 구성

실제 장치는 AMD Radeon RX 5500 4GB이며 NVIDIA/CUDA 장치가 아니다. 원래 환경의 LightGBM은 CPU 전용 빌드, PyTorch는 2.7.1+cpu였다. 기존 환경을 교체하지 않고 다음 별도 환경을 만들었다.

## LightGBM OpenCL

공식 LightGBM 4.7.0 소스와 SHA256을 검증한 MSYS2 UCRT64 도구/Boost/OpenCL 패키지로 `USE_GPU=ON` 라이브러리를 빌드했다. Boost 1.86 이후 SHA1 API와 번들 Boost.Compute의 호환성은 [상류 이슈](https://github.com/boostorg/compute/issues/889)를 근거로 kernel-cache 키의 digest 형식만 수정하고 해시를 기록했다.

실제 실행 로그에서 `GPU trainer`, AMD `gfx1012:xnack-` 장치, GPU로의 데이터 전송, 학습 완료를 확인했다. GPU에서 학습한 sklearn 모델을 기존 CPU 라이브러리로 다시 읽어 예측이 일치하는 것도 검사했다. 장치 시험용 합성 자료의 MAE는 태양광 예측 오차율이 아니다.

대형 공유 LightGBM은 GPU를 사용하고, 한 스레드의 작은 발전소별 모델 및 AMD를 직접 지원하지 않는 XGBoost/CatBoost 후보는 CPU를 병행한다. 이전에 끝난 CPU OOF 파일은 실제 CPU 결과로 보존하며 GPU 결과라고 바꾸지 않는다. `gpu_execution.json`에 CPU 캐시 목록·전환 시각·GPU 라이브러리와 실행 소스 해시가 있다. 원래 max_bin=255와 모델 설정은 유지한다. GPU의 부동소수 계산 결과는 CPU와 비트 단위로 같다고 가정하지 않는다.

OpenCL 방식은 histogram을 GPU에서 계산하고 나머지 작업에 CPU도 사용한다. [공식 설치 안내](https://lightgbm.readthedocs.io/en/stable/Installation-Guide.html), [장치 선택 안내](https://lightgbm.readthedocs.io/en/stable/GPU-Targets.html).

## 딥러닝 DirectML

별도 환경에 torch-directml 0.2.5.dev240914, PyTorch 2.4.1, NumPy 1.26.4, PyArrow 18.1.0을 설치했다. 기본 NumPy 2/PyArrow 26 환경과 격리한다. GPU 텐서는 RX 5500의 `privateuseone:1` 장치에 놓인다. PyTorch 패키지 이름의 `+cpu`는 DirectML GPU 실행 여부를 뜻하지 않는다.

GRU·TCN·attention의 실제 GPU 역전파와 손실 감소를 검사했다. 기본 AdamW의 DirectML lerp fallback을 피하기 위해, 표준 AdamW와 수치 일치를 검사한 기본 GPU 연산 최적화기를 사용한다. 가중치는 NumPy 배열로 저장하여 기존 CPU PyTorch 추론과 재로딩을 검증한다. GPU/CPU 출력의 비교 허용치는 발전소마다 다른 원시 단위가 아니라 학습 구간 자체 p99로 정규화하여 검사하고, 실제 CV 점수에는 내보낸 CPU 추론값을 쓴다.

실제 태양광 학습·평가 기록은 Ver8/Ver9 결과 보고서를 따른다. GPU 사용만으로 정확도가 개선된다고 주장하지 않는다.
