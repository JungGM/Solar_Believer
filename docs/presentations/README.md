# 10팀 태양광신도 발표 자료

편집 파일: [10team_solar_believer.pptx](10team_solar_believer.pptx)

- 12장, 2026-12-13 최신 코드·DB 검증 자료를 반영해 내보냈다.
- 텍스트·도형·표를 편집할 수 있으며 Docker 캡처는 PPTX 내부에 포함한다.
- 글꼴은 맑은 고딕, 코드 부분은 Consolas다.
- 다른 PC에서는 PPTX만 내려받아 PowerPoint에서 수정하면 된다.
- 수정 후 같은 경로에 저장하고 커밋한다. 다음 편집 전에는 먼저 pull한다.

`10team_solar_believer.source.json`과 `assets/docker-containers.png`는 원본 구조·이미지 백업이다.
JSON과 PowerPoint 수정 내용은 자동 동기화되지 않으므로 이후 최신 커밋의 PPTX를 기준으로 편집한다.

PostgreSQL 장은 요청대로 주제별 연결 틀만 유지했다. 자동예측 입력·실행·결과 보관,
호스트 실행기, 최신 API·웹 메뉴와 확률분포 기반 ESS 장을 반영했다.
Docker 캡처에서는 setup 행과 로그 부분을 잘라냈다. 원본 캡처도 자산 폴더에 보존한다.

반영 기준은 DB 통합 코드 커밋 `be08643`(0011), [자동예측](../AUTO_FORECAST.md),
[DB 구조](../DB_STRUCTURE.md), [DB 적용 검증](../DB_REFACTOR_VALIDATION.md),
[ESS](../ESS_SIMULATOR.md) 및 관련 검증 보고서다.
ESS 수치 예시는 저장 예측의 과거 재계산이며 상대 오차 30% 가정을 명시했다.
PPT 작업에서 운영 DB를 다시 변경하거나 실행 검증하지 않았으며, 0011 적용 보고서를 기준으로 반영했다.

DB 구조와 실제 데이터의 예측 처리 과정은 Git의
[DB 영역 구조도](../architecture/database-domains.svg)와
[데이터 흐름 구조도](../architecture/data-flow.svg)를 참조해 편집 가능한 도형으로 재구성했다.
API·모델·예측·ESS·정산·운영·웹 7개 영역 및 ESS 계산 상태/충방전/SOC 저장을 반영했다.
사용자 요청으로 PPT의 ESS → 정산은 자동 연결 흐름으로 표시했다.
이는 목표 구조이며, 기준 코드 `be08643`에는 ESS 수익의 정산 자동 반영이 아직 구현되지 않았음을 발표자 노트에 기록했다.

내보낸 12장 PPTX의 패키지·글꼴·배치 검사 및 Artifact Tool 재가져오기를 통과했다.
PowerPoint에서 직접 실행해 확인한 결과는 아니다.
