# 최종 모델 DB 저장과 다른 PC에서의 복원

최종 바이너리 자체를 공유 PostgreSQL의 `model_artifact_blobs.content`(BYTEA)에 저장한다.
로컬 경로만 등록한 것이 아니다. `model_versions.sha256 = model_artifact_blobs.sha256`으로 연결한다.
`model_versions`에는 버전·아티팩트 상대 경로·입력 계약·평가 결과를 저장한다.
blob의 `manifest`에는 실제 학습 구조, 조건별 비중, 1일 추론 비중, 코드 커밋/소스 해시,
의존성, 원천 자료 스냅샷 명세, 평가 자격과 발표용 기록을 저장한다.

스키마는 Alembic `0005`로 추가한다. 새 모델의 등록 상태는 `candidate`, 활성 값은 `false`다.
직렬화·추론 검증과 정확도 목표 달성을 구분한다. 웹 모델 승인·활성화와 화면 연결은 별도 작업이다.
기존 Ver1 분석 정의와 사용자가 수정한 비중, 기존 활성 모델은 이 저장 작업에서 변경하지 않는다.

```powershell
.venv/Scripts/python.exe -m alembic -c backend/alembic.ini upgrade head
.venv/Scripts/python.exe -m scripts.store_solar_final_models publish --family Ver2
.venv/Scripts/python.exe -m scripts.store_solar_final_models publish --family Ver3
.venv/Scripts/python.exe -m scripts.store_solar_final_models publish --family Ver4
```

각 계열의 최종 파일 두 개가 생성되고 `experiment_complete.json` 검증 표시가 있어야 등록할 수 있다.
DB에서 다시 읽은 전체 바이트의 SHA-256과 로컬 파일을 대조한 후 `db_registration.json`을 기록한다.
같은 버전·같은 파일을 재등록하면 중복 학습 이력을 만들지 않는다. 같은 버전의 다른 바이너리는 덮어쓰지 않는다.

다른 PC에서도 같은 DB와 코드/의존성을 사용하면 파일을 복원할 수 있다.

```powershell
.venv/Scripts/python.exe -m scripts.store_solar_final_models fetch --version Ver2_2 --destination artifacts
.venv/Scripts/python.exe -m scripts.store_solar_final_models fetch --version Ver3_2 --destination artifacts
.venv/Scripts/python.exe -m scripts.store_solar_final_models fetch --version Ver4_2 --destination artifacts
```

복원 위치는 등록된 상대 경로 아래이며, 기존의 다른 파일은 덮어쓰지 않는다.
복원 명령은 바이트·해시를 확인해 저장하며 모델을 역직렬화하거나 실행하지 않는다.
추론에는 해당 커밋의 `scripts` 모듈과 `requirements-models.txt`가 필요하다.
DB 저장·복원 명령에는 `backend/requirements.txt`의 DB 의존성도 설치한다.
실측 발전량은 추론 입력이 아니다. 출력은 발전소 원천 자료의 단위이며 검증된 kWh라고 가정하지 않는다.

```sql
SELECT v.version, v.status, v.active, v.sha256, b.size_bytes,
       b.manifest->>'family' AS family
FROM model_versions v JOIN model_artifact_blobs b USING (sha256)
ORDER BY v.version;
```

등록 결과는 각 계열의 `docs/reports/.../db_registration.json`을 확인한다.
웹의 기존 `model_analysis_variants`는 편집 가능한 분석 정의 테이블이며, 실제 바이너리 저장소와 구분한다.
운영 예보 연결 때는 실제 입수한 예보의 기준 시각과 시간 구간을 입력 계약에 맞춰야 한다.
현재 과거 평가 도우미의 `historical_fixed_lead` 조회를 실시간 예보 공급으로 간주하지 않는다.
