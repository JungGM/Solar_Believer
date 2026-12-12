> 역사 기록: 현재 구조는 [0011 전체 구조](DB_STRUCTURE.md)와 [적용 결과](DB_UNIFIED_0011_20261213.md)를 따릅니다.

# DB 영역 변경·ESS 제한 적용 결과

> 현재 구조는 2026-12-13 `0010` [DB 물리 구조](DB_STRUCTURE.md)를 따른다. 아래 내용은 이전 구조·작업의 역사적 기록이다.

적용 시각: 2026-12-12 08:58 KST. 대상은 실행 원본 `C:/Users/jgm20/Solar_Believer`와 로컬 Docker PostgreSQL이다.

## DB 적용 결과

- Alembic `0007` → `0008` 적용 완료.
- public 테이블·뷰 26개, 수집기 스키마 21개의 이름을 변경했다. 현재 기본 테이블 139개, 뷰 2개다.
- 변경 전 관계 객체 330개의 OID와 저장 파일 식별자가 모두 유지됐다. 여기에는 테이블·인덱스·시퀀스·기존 뷰가 포함된다.
- 외래키 11개의 제약 객체·자식/부모 테이블·참조 컬럼이 유지됐다.
- 모델·학습·발전소·자원·좌표·예측·적재 장부의 비교 대상 행 수가 모두 유지됐다. 전체 대형 시계열 행을 재계산한 검증은 아니다.
- 모델 장부·바이너리 각각 20개, 원천 자원 137개, 예보 위치 85개를 확인했다.
- `ops_database_catalog` 뷰에서 영역별 관계·통계 추정 행 수·저장 크기를 조회할 수 있다.

근거: [객체·외래키·행 수 비교](reports/db_domains_20261212.json), [적용 전 스키마](db/schema_before_domains_20261212.sql), [적용 후 스키마](db/schema_20261212.sql), [현재 DB 스냅샷](db/runtime_snapshot_20261212.json).
SQL 덤프는 구조 전용이며 전체 행 데이터 백업이 아니다.

## ESS 웹 수정 결과

- 저장된 예측이 있는 발전소 중 최근 연속 실측 조건을 통과한 **22개만 표시**, **89개 제외**를 실제 API에서 확인했다. 이 개수는 실측 수집과 시간 경과에 따라 변한다.
- 기준: 최근 7개 완료일 매일 24시간 유효 실측, 매일 양수 발전, 마지막 유효 실측 48시간 이내. 기준 완료일은 어제 또는 그제다.
- 품질 이상·학습 보류, 운영 중지, 등록 원천 불일치, 비태양광도 제외한다.
- 웹 선택 목록과 상세 조회에 동일한 조건을 적용한다. 저장 예측 ID를 직접 넣어 시뮬레이션을 요청해도 서버에서 다시 검사한다.
- 실제 제외 발전소의 상세 조회와 시뮬레이션은 각각 HTTP 409, 허용 발전소의 저장 예측 기반 시뮬레이션은 HTTP 200을 확인했다.
- 서비스 중인 프런트엔드 번들에서 연속 실측 안내와 실행 조건이 반영됐음을 확인했다. API 준비 상태도 정상이다.

근거: [ESS 실제 API·배포 확인](reports/ess_eligibility_20261212.json).
기존 발전량·예측 원본은 보존하며 후보 목록 제한을 위해 데이터를 삭제하지 않는다.

## 검증

관련 SQLite·PostgreSQL 테스트 **89개 통과**.

```powershell
$env:RUN_POSTGRES_TESTS='1'
.venv/Scripts/python.exe -m pytest scripts/tests/test_database_domains.py backend/tests/test_collection.py backend/tests/test_weather_map.py backend/tests/test_ess_forecasts.py backend/tests/test_generation_quality.py scripts/tests/test_postgres_ingestion.py scripts/tests/test_open_meteo.py scripts/tests/test_location_mapping.py scripts/tests/test_ewp.py scripts/tests/test_auto_forecast_worker.py -q
```

임시 DB에 실제 이전 구조를 복원해 upgrade/downgrade 시 객체·저장 파일·샘플 행·이어받기 장부가 유지되는지 검증했다. 빈 DB에서 초기 버전부터 `head`까지 적용하는 경우도 통과했다.
ESS 테스트에는 누락 시간·하루 전체 0·잘못된 원천·최신 음수 수정본·오래된 실측의 제외와 직접 시뮬레이션 차단이 포함된다.
테스트용 기상 DB 연결이 닫히지 않아 정리가 멈추던 fixture를 수정했고, 기존 5일 기상 문맥 수집 범위에 맞게 오래된 테스트 기대값을 갱신했다.
새 코드의 문법·미정의 이름 검사와 전체 Docker 이미지 빌드도 통과했다.

전체 backend SQLite 테스트에서는 기존 야간 발전량 정책과 충돌하는 기대값 6건이 남아 있다. 변경 전 모델 코드로도 같은 6건이 실패하는 것을 확인했으며, 이번 변경과 무관한 발전량 정책·기대값은 바꾸지 않았다. 전체 테스트가 통과했다고 주장하지 않는다.

## 실행 상태

웹 API·프런트엔드·수집기·스케줄러를 새 이미지로 재시작했다. 호스트 자동 예측 작업도 다시 시작했고 새 모델 실행 완료 로그를 확인했다.
웹의 실제 ESS 설비 운전이나 외부 전력 거래를 실행한 것은 아니며, 저장된 예측과 SMP를 이용한 기존 모의 계산이다.
