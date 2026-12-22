"""Build the final Korean archive report from repository evidence, without starting services."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image, KeepTogether
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.graphics import renderSVG

parser = argparse.ArgumentParser()
parser.add_argument('--repo', type=Path, required=True)
parser.add_argument('--ppt', type=Path, required=True)
args = parser.parse_args()
repo = args.repo.resolve()
out = repo / 'docs/final'
out.mkdir(parents=True, exist_ok=True)

MAIN = r'''# 태양광신도 Solar Believer 최종 보고서

10팀 | 정기명 · 김수영 | 최종 정리일 2026-12-22

데이터 수집, 품질 점검, PostgreSQL 저장, 특성공학, 모델 연구, 자동예측, 웹 서비스, ESS 시뮬레이션 및 프로젝트 종료 기록

## 1. 보고서의 범위와 근거

이 보고서는 프로젝트 종료 시점에 보존한 실제 코드, 구성, 데이터 사전, 모델 실험 보고서, 검증 영수증과 사용자가 지정한 최종 PowerPoint를 통합한 기록이다. 실행 원본은 Windows의 Solar_Believer 저장소이며 OneDrive의 동명 폴더는 이전 사본이다. 과거 설계, 구현 완료, 당시 검증, 종료 시점의 정지 상태를 구분했다. 보고서 작성을 위해 API 수집, 재학습 또는 운영 DB를 다시 실행하지 않았다.

수치의 기준시점은 항목마다 다르다. 데이터 품질 검사는 2022-01-01부터 2026-10-31까지, 최신 공통 성능표는 저장된 Ver10 최종 비교 보고서, 수집 누적량은 2026-12-21 00:57 KST 스냅샷, DB 구조는 2026-12-13 적용한 0011을 따른다. 현재 시점의 새 실측 집계로 표현하지 않는다.

본문은 프로젝트를 처음 읽는 사람을 위한 종합 설명이다. 뒤의 기술 부록은 주요 원문을 출처 경로와 함께 보존하며, 파일 목록과 해시 매니페스트는 근거를 찾는 색인이다. 부록의 실행 명령은 재현용 과거 설명이며 종료 후 다시 실행하라는 지시가 아니다. 외부 규정·가격·시장 참여요건을 새로 조사한 문서는 아니다.

## 2. 목적, 요구사항과 최종 도달 범위

발전소별 실측과 예보는 출처, 자원 ID, 단위, 시간 구간, 제공 시점과 수정 이력이 다르다. 프로젝트는 이 차이를 추적 가능한 저장 체계로 모으고, 같은 입력과 모델 버전으로 발전량 예측을 비교하며, 저장 예측과 SMP를 이용해 태양광 연계 ESS 운용을 모의계산하는 통합 환경을 구축했다.

초기 VPP 확장 기획과 최종 구현은 다르다. 지속 수집 발전기 200개 이상, 여러 VPP 구성, 실정산 연계는 초기 목표의 기록이며 달성한 기능으로 계산하지 않는다. 현재의 핵심은 개별 발전소 자료와 모델·예측·ESS 결과의 연결이다.

| 구분 | 최종 기록 |
|---|---|
| 구현 | 발전사 5곳, GFS/JMA, SMP 수집·보존과 위치 연결 |
| 구현 | 모델 학습·버전·바이너리·입력 및 출력 추적 |
| 구현 | 호스트 자동예측, 실측 비교, 웹 조회, ESS SDP 모의계산 |
| 연구 성과 | 20개 등록 최종 모델의 공통 모집단 비교, 데이터 품질 격리 |
| 미달 | 발전소별 WAPE 평균 10% 미만 목표 |
| 미완료 | 실제 ESS 제어, 확정 정산 엔진, VPP 자동 편성 및 시장 참여 검증 |
| 종료 | 서비스와 수집·추론을 종료하고 최종 산출물을 Git에 보관 |

## 3. 전체 아키텍처와 구성의 변화

외부 발전사·기상·시장 API를 기관별 Python 수집기가 호출하고 PostgreSQL에 원문과 서비스용 숫자값을 저장한다. 호스트 Python은 동결 입력을 만들어 학습·추론하고, FastAPI는 DB 조회와 계산을 제공하며, Nginx를 통과한 브라우저는 React 화면으로 결과를 확인한다. 웹 자산도 DB에 게시하는 구성이 있다.

Docker는 DB, 웹 백엔드·프런트엔드, 기관별 수집기, 위치 동기화와 일회성 설치 서비스를 담당했다. Windows 가상환경은 모델 학습과 자동예측을 담당했다. Docker 안의 job-scheduler에는 기존 predict/retrain 예약 경로가 있지만 실제 호스트 자동예측을 대신하지 않는다. 예약 정의가 존재한다는 사실만으로 자동학습이 완성되었다고 볼 수 없다.

초기 통합 수집기는 기관별 독립 수집기로 분리했다. 기상 입력은 Open-Meteo 경유 GFS/JMA 중심으로 정리했고 미사용 KMA 경로는 운영 구성에서 제외했다. DB는 0011에서 API·모델·예측·ESS·정산·운영·웹의 7개 업무 영역으로 통합했다. 과거 수동 실험은 보존하고 사용자 화면은 저장 자동예측 중심으로 개편했다.

## 4. 외부 API와 수집 대상

| 원천 | 내용 | 프로젝트에서의 역할 |
|---|---|---|
| 한국남동발전 KOEN | 발전소별 실측 | 학습 정답·이력·평가 |
| 한국남부발전 KOSPO | 발전소별 실측 | 학습 정답·이력·평가 |
| 한국중부발전 KOMIPO | 발전소별 실측 | 학습 정답·이력·평가 |
| 한국서부발전 IWEST | 발전소별 실측 | 학습 정답·이력·평가 |
| 한국동서발전 EWP | 공개 데이터셋 발전 실측 | 전체 페이지 대조·저장 |
| Open-Meteo GFS Global | NOAA 계열 수치예보 | 기온·운량·일사·바람 등 |
| Open-Meteo JMA GSM | 일본 기상청 계열 수치예보 | 별도 예보 전문가·비교 입력 |
| 전력거래소 KPX SMP | 육지·제주 시간별 가격 | ESS 모의 판매수익 |

발전사 수집기는 최신 조회를 우선하고 남은 호출 예산으로 과거 공백을 복구했다. 실패나 빈 응답을 완료로 바꾸지 않는다. GFS와 JMA는 같은 제공처의 호출 장부와 트랜잭션 잠금을 공유하므로 프로세스를 둘로 나눠도 호출 한도가 늘어나지 않는다. 제공처 미발표, 오류, 할당량 초과와 실제 누락은 구분한다.

원문 응답, 요청 ID, 참조·유효·수신 시각, 원천 자원 ID와 수정 이력을 보존했다. 기상 fixed24/fixed48 과거 자료는 특정 시각에 실제 수신한 운영 예보와 같다고 인증하지 않는다. 결측 변수와 미제공 변수는 0으로 바꾸지 않는다. GFS 초기 연도 일사 결측을 발전량 0 또는 일사 0으로 오인하지 않는다.

## 5. 저장량과 시간·단위 계약

수집 누적량 표는 뒤의 자동 생성 스냅샷 절에 원천별로 제시한다. 발전 실측 4,128,720행, SMP 87,144행, 기상 스냅샷 12,966,336행이 2026-12-21 00:57 KST 기록에 있다. 기상은 예보 회차·리드 버전이 포함되어 행 수가 많으며 동일 시각의 독립 실측 개수로 읽지 않는다. 최소·최대 시각은 연속 전기간 수집 완료의 증거가 아니다.

발전 구간 [t,t+1h)에는 기상예보 t+1h를 연결한다. KST의 시간 시작과 시간 끝을 구분하며 DB 시간대와 표시 시간대를 분리한다. 자동예측은 36시간을 넘긴 최신 예보를 사용하지 않는다. 과거 발전 이력은 대상보다 최소 96시간 이전을 사용하며 별도의 입수시각 조건도 유지한다.

원천값은 prediction_raw와 실측 원문으로 보존한다. 검증되지 않은 발전 단위를 임의로 kWh로 인증하지 않는다. 웹의 kWh 표시는 기존 표시 정책을 재사용하며 동서발전 15099650 원천 Wh는 1000으로 나눈다. 표시상의 환산과 원천 DB 수정은 별개다. 발전량 kWh와 순간출력 kW는 같은 값이 아니다.

## 6. 품질 점검, 이상 사례와 학습 모집단

2022-01-01부터 2026-10-31까지 114개 발전소, 3,118,104행을 읽기 전용 스냅샷으로 확인했다. 36개는 시간 분포 등으로 학습 부적합, 2개는 양수 실측 없이 0만 기록되어 보류했다. 최종 76개 발전소, 2,050,474행을 학습에 허용했다. 값 없음·비유한 수치는 356행, 음수와 중복 키는 각각 0행이었다.

한 시각에 전체 에너지의 80% 이상이 집중되거나 양수 발생일의 90% 이상에서 하루 에너지의 80% 이상이 한 시간에 몰리면 발전소 전체를 격리했다. 월별 검사에서는 양수 기록 14일 이상, 태양 고도 -6도 미만 시간의 에너지 비중 20% 초과, 자체 최대 월 에너지의 2% 이상 조건을 함께 사용했다. 예측 오차가 크다는 이유로 발전소를 빼지 않았다.

인천·보령의 한 시간 집중은 시간별 응답 학습에 부적합하다는 판정이며 원천 총량이 거짓이라는 단정이 아니다. 서천·제주의 전구간 0은 결측이 아니라 학습 보류 사유다. 화성남양연료전지는 검토된 발전원 정보에 따른 비태양광 원천으로 태양광 학습·자동예측·ESS에서 분리했다. 야간 발전이라는 현상만으로 발전원 종류를 정하지 않았다.

원본 DB를 고치지 않고 학습용 복사본에서 제외했다. 누락을 0으로 채우거나 집중값을 임의로 여러 시간에 나누지 않았다. 규모 변화도 독립 근거 없이 단위 오류로 단정하지 않았다. 기존 평가 239,680행에서 시간 계약 문제 12,360행을 제외한 정상 공통 227,320행으로 이전·신규 모델을 다시 비교했다.

## 7. PostgreSQL 구조와 보존 설계

0011 기준 업무 스키마는 api, model, prediction, ess, settlement, system, web이다. public에는 Alembic 버전만 남는다. 하위 원본 파티션을 접은 논리 테이블은 DB 버전 포함 53개, 뷰는 4개다. 물리 기본 테이블 138개에는 부모 5개와 하위 파티션 85개가 포함되므로 업무 테이블 수와 혼동하지 않는다. FK는 파티션 상속 중복을 제외하면 37개다.

api는 제공처·자원·발전소·위치, 실측·가격·기상, 호출 장부·응답 원문을 소유한다. model은 학습 실행·버전·바이너리·분석·수동 실험을, prediction은 자동예측 입력·실행·출력·보정 분포·실측 비교를 소유한다. ess는 계산 상태·설정과 시간별 충방전·SOC를, settlement는 보존 정산·VPP 구조를 소유한다. system은 작업·수집 상태, web은 웹 배포 자산을 소유한다.

기관·과거·실시간·복구별 18개 원본 스키마는 api.collection_streams와 api.raw_* 파티션으로 통합했다. 스트림의 출처와 수집 방식은 컬럼으로 구분하며 기존 요청 ID·자원 키를 유지했다. 원문과 서비스 숫자 테이블은 각각 감사와 조회라는 역할을 가진다.

0011 적용 당시 기존 132개 관계 객체의 OID·파일 번호 보존, 실측·시장·서비스 예보·데모 4,367,691건의 건수·ID 합·필드 체크섬 일치, 원본 339,051행의 전후 건수 일치가 기록돼 있다. 이는 해당 이전의 검증이며 이후 모든 수집을 포함한 최종 백업 검증은 아니다.

## 8. 특성공학과 정보 누출 방지

공통 입력은 GFS/JMA 예보, 위치·태양 위치, 일사·운량·온습도·바람, 예보 제공처와 리드 간 차이, 허용된 과거 발전 이력이다. 시각·계절 주기, 청천 대비 일사, 직접·산란 성분과 물리 대리 특성을 계열별로 선택했다. 실제 설치 경사각·모듈 온도·인증 용량이 없는 경우 이를 가정 또는 대리값으로 표시했다.

시간순 OOF는 검증 시점 이후의 행을 학습에 넣지 않는다. 발전 이력을 쓰는 전문가는 최소 96시간 이전 자료만 사용한다. 후보 선택, 결합 전략 선택, 최종 전체 적합, 회고적 성능 재계산은 별도 단계다. 학습 입력과 평가 정답을 포함한 해시·스냅샷을 남긴다.

신경망의 예보 문맥도 추론 시 동결한 동일 예보 bank로 교체하며 실행 중 새 DB 값이나 학습 시 저장 bank를 섞지 않는다. 미래 유효시각의 예보가 포함되더라도 참조시각 조건을 따져야 하며 과거 fixed-lead의 산술 기준을 실제 발행·입수 인증으로 표현하지 않는다.

## 9. 모델 연구의 계보

| 계열 | 연구 방향 | 등록 비교 목록 |
|---|---|---|
| Ver1 | 기존 JMA 모델 보존·공통 구조 재평가 | 2개 |
| Ver2 | JMA 전기간 재학습·동적/비선형 결합 | 2개 |
| Ver3 | JMA와 GFS 결합·지역/공통 전문가 확장 | 2개 |
| Ver4 | 물리 반응·분위수·제공처별 후보 확장 | 2개 |
| Ver5 | 최소 96시간 전 발전 이력·규모 상태 | 2개 |
| Ver6 | WAPE 목적 LAD·과거 창·적응 비교 | 3개 |
| Ver7 | 공간·주제별 오차 공유 설계·실험 | 최종 20개 목록 제외 |
| Ver8 | 물리·기상·발전 이력 직접 예측 | 2개 |
| Ver9 | GRU·Transformer·TCN 등 신경망 | 2개 |
| Ver10 | 새 ML/DL 풀·조건부 LAD·정제 자료 | 3개 |
| Ver11 | 경사면 일사·냉각·다층 구름·공간 문맥 | 진행 기록, 완료 미확인 |

새 버전이 항상 더 우수하지 않았다. Ver9 딥러닝 단독과 Ver10 딥러닝 전용은 일부 비교에서 ML 결합보다 나빴다. 후보·탐색·불채택 기록도 성과 해석에 필요하다. Ver11 폴더의 진행·GPU 확인 파일은 최종 적합·추론 검증·DB 등록 완료를 의미하지 않는다. 종료 시 해당 완료 결과가 확인되지 않았다.

## 10. 최종 모델의 결합과 하이퍼파라미터

Ver10_1은 새 딥러닝 후보, Ver10_2는 새 머신러닝 후보, Ver10_3은 혼합 후보에서 선택한다. 후보는 LightGBM, XGBoost, CatBoost, ExtraTrees, RandomForest, HistGradientBoosting과 Transformer, GRU, TCN, MLP, ResNet 등이다. 서로 다른 학습기가 같은 원천 단위 발전량을 출력한 뒤 결합하며 트리 출력이 Transformer에 직렬로 들어가는 공통 구조가 아니다.

과거 OOF 예측으로 Greedy 후보 선별과 발전소·구름 조건별 LAD 비중표를 만들었다. 비중은 비음수·합 1이며 표본이 부족한 조건은 공통 비중으로 축소한다. 현재 실측이나 현재 오차로 유리한 전문가를 고르는 oracle을 사용하지 않는다. Transformer 내부 attention과 최종 전문가 비중도 다르다.

과거 30일 발전량 p99의 1.2배·1.5배 상한과 상한 없음은 2025년 OOF에서 비교했다. 최종 선택은 fitted_architecture.json에 기록된다. 상한은 인증 설비용량이 아니다. 적용 전 예측과 상한 적용 여부를 추적하며 태양 야간에는 정의된 0 정책을 적용한다. 실제 채택 전문가·파라미터·파일 SHA는 기술 부록의 자동 추출 표와 원본 JSON에서 확인한다.

탐색·OOF에는 발전소 균형 표본을, 최종 적합에는 정상 전체 행을 사용했다. 두 예산을 동일하다고 표시하지 않는다. 전량 적합 후 주간 양수 출력이 붕괴한 후보는 별도 진단에서 제외했으며 이 절차 때문에 엄격한 중첩 교차검증이라고 부르지 않는다. 최종 비중표는 11월 기준 동결본이며 이후 적응에는 재학습이 필요하다.

## 11. 평가 방법과 성능 해석

발전소별 WAPE(%) = 100 × 절대오차 합 / 실측 절댓값 합이다. 전체 점수는 유효 발전소별 WAPE의 동일 비중 산술평균이다. 실측 합이 0인 집합의 WAPE는 미정의다. MAE와 RMSE는 원천 단위로 별도 기록하며 용량 NMAE와 혼용하지 않는다.

후보 선택은 2025년 사계절 OOF, 결합 선택은 2025년 4~12월 OOF, 공통 성능표는 정상 공통 2026년 1~10월과 11월 3~28일을 사용한다. 개발 중 이미 본 기간의 재평가이므로 새 블라인드 시험이나 사전 발행 운영 실적이 아니다. Ver1의 11월 저장 예측 없음은 0% 오차로 바꾸지 않는다.

정상 공통 1~10월 최저 WAPE는 Ver8_2의 25.491%, 11월 최저는 Ver10_2의 28.912%다. 10% 미만 목표는 미달했다. 서로 다른 모집단·기간의 점수, 학습 손실 또는 논문 지표로 달성을 대신 판정하지 않는다. 20개 전체 비교는 기술 부록의 원문 표를 보존했다.

## 12. 자동예측과 작업 상태

기상 수집기가 예보를 저장하면 Windows 예약 작업 SolarBeliever-AutoForecast가 창 없는 Python의 scripts.auto_forecast_service를 실행했다. 로그인·5분 보완·비정상 종료 재시작 설정과 DB advisory lock을 통해 중복 실행을 막았다. 실행기는 15초 간격 확인, 최신 실측일·그 다음날·오늘·내일 대상, 등록·추론 검증 모델별 24시간 결과를 처리했으며 자동 재학습은 하지 않았다.

현재 최근 7일 실측 및 양수 실측, 품질·운영 상태, 모델 지원, 위치와 유효 예보 조건을 검사했다. anomaly/hold, 운영 중지, 최근 양수 실측 없음은 제외 사유다. 입력 값·좌표·request ID·수신/참조시각·발전 이력을 동결하고 입력 해시와 모델 파일 해시로 중복을 막았다. 정확히 24시간의 유한·비음수 출력을 확인한 뒤 모델 배치 트랜잭션으로 저장했다.

입력 부족·좌표 미연결·미지원 모델의 원인을 숨기지 않는다. 새 계산 실패 때 기존 완료값은 유지하되 이전 예측임을 표시한다. 과거 날짜를 뒤늦게 계산한 결과는 당시 사전 예측이 아니다. 실행기 heartbeat·DB 소유권·최신 수신·모델 바이트·24시간 결과를 함께 확인해야 실제 가동 상태를 판단할 수 있다.

## 13. 웹 기능과 사용자 흐름

| 화면 | 주요 내용 |
|---|---|
| 홈 | 서버·DB·수집·예측 상태, 전체 운영 현황 |
| 발전량 예측 | 날짜·발전사·모델·발전소, 지도, 시간별 곡선, 다중 모델·실측 오차 |
| ESS | 예측 선택, 배터리 설정, 확률분포·정책·수익·SOC 비교 |
| 발전기 이력 | 위치, 원천 정보, 실측, 수집 상태와 품질 |
| 날씨·예보 비교 | GFS/JMA, 변수·시간대·위치, 수신·참조 시각 |
| 모델 구조·평가 | 계열, 전문가·특성·파라미터, 결합 비중, 성능 |
| 데이터·모델 관리 | 출처별 자료·수집 현황·작업 이력 |

모델 비중 편집은 분석용 DB 정의의 비교·복사·저장 기능이다. 원래 학습 파일을 재학습하거나 운영 모델로 자동 교체하지 않는다. revision 충돌 검사와 번호 직렬화가 있으며 개별 예측 근거가 없는 수정안의 성능은 미계산으로 표시한다. 삭제된 수동 실험 메뉴나 과거 VPP 기획 화면을 현재 기능으로 되살려 설명하지 않는다.

## 14. FastAPI와 응답·요청의 책임

FastAPI는 단순 외부 수집기 목록이 아니라 화면 자산 제공, 발전·기상·가격·지도 조회, 예측·실측 비교, 모델 분석, ESS 계산과 운영 상태를 연결하는 서비스 백엔드다. 외부 API 호출 수집기와 호스트 모델 실행기는 공통 DB를 공유하는 별도 구성이다.

자동예측 status/records/history는 저장 상태를 조회한다. ESS는 저장 output ID로 서버에서 예측·실측·날짜·지역을 다시 조회하고 SMP도 서버에서 재검사한다. 24시간 미완성·중복·비유한 값은 계산 완료 결과로 수락하지 않는다. 현재 소스의 HTTP 메서드·경로 목록을 부록에 자동 추출해 보존했다. 목록에는 호환·과거 경로가 있을 수 있으며 모든 경로가 현재 메뉴에 노출된다는 뜻은 아니다.

## 15. ESS 문제 정의와 에너지 제약

비교 기준은 ESS 없이 발전 즉시 판매하는 경우다. 태양광만 충전하며 계통 구매 충전은 없다. 충전·방전 동시 금지, 효율·출력·SOC 범위, 최소 SOC 시작·종료를 적용한다. 미래에 방전할 수 없는 잔량을 저장하지 않도록 종료 도달 조건을 포함한다. 실제 장치 제어나 투자 타당성 분석이 아니라 유한시간 운용 시뮬레이터다.

배터리 에너지 E와 시간 t를 상태로 두고 현재 시간의 발전량을 관측한 뒤 행동한다. 가치함수는 V[t,E] = 시나리오 확률별 {즉시 판매수익 - 열화비용 + 다음 가치}의 최적 행동 기대값이다. 미래 실측을 미리 넣지 않는다. 기본 41개 SOC 격자·경계점·선형보간을 사용하는 근사 SDP이며 격자 오차가 존재한다.

한 시간 구간의 에너지 수지는 E_next = E + 충전효율 × AC충전량 - AC방전량 / 방전효율이다. 직접 판매량은 태양광 발전량에서 AC충전량을 뺀 값이며 판매량에는 AC방전량을 더한다. kW 출력 제한은 구간 길이를 곱한 kWh 제한으로 적용한다. 상세 구현은 ess.py와 부록 원문을 따른다.

## 16. 불확실성 분포, 정책과 실측 비교

중심 예측은 P50으로 유지한다. 정규분포를 Gauss-Hermite 5점으로 근사하고 음수 발전량은 0으로 제한한다. 중심 예측 0에서는 0·확률 100%다. 시간별 오차 독립을 가정한다. 화면의 노드·확률과 SDP의 실제 계산 노드는 일치시킨다. 0 하한 처리 이후 기대값은 중심값과 달라질 수 있다.

최근 90일 중 같은 모델 ID·파일 해시·원천의 유효 사전 예측 오차에서 폭을 추정한다. 같은 발전소 48표본을 우선하고 부족하면 원천 묶음 96표본 이상을 사용한다. 낮은 출력 시간은 상대 오차 폭 추정에서 제외한다. 과거 재계산과 미래 입수 자료를 보정 표본으로 섞지 않는다. 표본이 부족하면 상대 표준편차 30%의 가정 분포임을 표시한다.

P10/P90은 연속 정규분포의 명목 구간이며 5점 노드의 경험분위수와 같지 않다. 분포가 정규이고 오차가 시간 독립이라는 가정은 구간 적중률의 보장이 아니다. 실측 비교는 확보 시간만 평가하고 일수익 실측 경로는 24시간이 모두 있을 때 계산한다. 비교 스냅샷은 계산 당시 고정되므로 새 실측을 반영하려면 새 계산이 필요하다.

정책표의 SOC별 열은 한 개의 실행 경로가 아니다. 실제 재현 경로는 현재 발전량을 관측해 같은 가치함수에서 행동하며 다음 SOC를 에너지 수지로 계산한다. 예측 경로와 실측 경로, 기대수익은 서로 다른 결과다.

## 17. ESS 수익과 표시의 해석

즉시 판매 수익은 시간별 발전량과 같은 시간 SMP의 곱을 합한 값이다. ESS 순수익은 직접 판매와 방전 판매 수익에서 설정 열화비용을 뺀 값이며 추가 운영이익은 즉시 판매 대비 차이다. 음수도 그대로 표시한다. 열화비용은 AC측 충전·방전량 합에 단가를 곱한 단순 모형이다.

태양광 충전 전용이므로 밤 SMP가 낮아도 태양광이 없으면 충전하지 않는다. 충전 시각의 가격은 구매비가 아니라 즉시 팔지 않는 기회비용이다. 왕복효율 R에서 충전 1kWh의 차익은 R × 이후 가격 - 현재 가격 - (1+R) × 열화비용이다. 효율 95%·95%라면 R은 90.25%이며 가격차가 손실·비용보다 작을 때 대기가 정상이다.

SMP 미래 예측 모델은 없다. 과거 가격을 넣은 계산을 당시 확정 미래 가격을 알고 한 성과로 표현하지 않는다. 설치비·고정비·세금·수수료·REC·출력제한·공유 송전 한도·거래 적격성은 제외했다. ESS 수익을 정산 장부에 자동 반영하거나 배터리 자산·실장치를 등록하는 기능도 없다.

## 18. 트랜잭션, 장애 처리와 검증

ESS는 계산 시작 시 running을 기록하고 시간별 SOC·충방전·분포·실측 비교와 completed를 같은 트랜잭션으로 확정한다. 실패는 failed로 기록하며 부분 결과를 완료로 노출하지 않는다. 프로세스 강제 종료 후 남은 running 상태의 자동 판정·복구는 별도 미완료 과제다.

브라우저는 선택·설정이 바뀌면 진행 요청을 취소하고 이전 응답을 버린다. 완료 응답의 발전소·날짜·모델·설정, 24시간 시계열, SOC 에너지 수지, 출력·종료 제약, 확률 합, 집계·수익을 검증한 뒤 결과를 한 번에 적용한다. 충방전 그래프는 큰 발전량과 눈금을 분리하고 대기 사유를 보여준다.

0011 관련 기능 테스트 134개와 마이그레이션 전용 6개 통과 기록이 있다. ESS 문서에는 확정 발전량의 SDP를 독립 선형계획 결과와 비교하고 2시간 확률 문제를 손계산과 비교한 기록이 있다. 분포·미래 입수 차단·실측 일부 비교 및 브라우저 응답 검증도 기록돼 있다. 이 수치들은 각 시점·범위의 결과이며 이번 보고서에서 전체 회귀를 새로 실행한 것은 아니다. 과거 dashboard/workspace 실패 기록이 있어 전체 저장소의 모든 테스트 통과를 주장하지 않는다.

## 19. 배포, 백업과 보존의 한계

서버와 PostgreSQL은 이 PC에 있었고 GitHub는 코드·문서 보관소였다. Nginx·FastAPI·DB, 호스트 실행기와 HTTPS 터널의 상태가 모두 필요했다. Tailscale Funnel로 웹을 공개했으며 비공개 TCP DB 전달도 별도 설정되어 있었다. 서비스 종료 시 이 전달 설정을 제거한다.

실제 DB는 Docker named volume에 있었고 모델은 호스트 artifacts와 DB 바이너리에 있었다. 구조 전용 SQL은 원문·실측·예측·모델 바이트를 복구하는 전체 백업이 아니다. Git에 있는 과거 분할 백업도 종료 시점 전체 DB를 자동 포함하지 않는다. 사용자의 전체 삭제 요청에 따라 종료 시점 운영 데이터를 보존하는 새 전체 DB 백업은 생성하지 않는다.

원격 Git에는 최종 보고서·원문·생성 코드·최종 PPT·기존 편집 JSON과 근거 문서를 보존한다. 실제 모델 대용량 파일과 원천 데이터는 기존 Git 제외 정책을 따른다. 이 보고서는 방법과 결과의 기록이지 원시 DB를 대신하는 복원본이 아니다.

## 20. API 인증정보와 종료 작업의 범위

로컬 환경 파일에는 DB 비밀번호와 DATA_GO_KR_API_KEY 등이 있었다. 인증값은 보고서·매니페스트에 기록하지 않는다. 소스에 들어 있던 공공데이터 인증키 기본값은 제거하고 환경변수 주입 방식만 남긴다. 로컬 환경 파일과 수집 캐시·가상환경은 실행 원본 및 이전 사본을 삭제할 때 함께 제거한다.

파일에서 키를 지우는 것과 제공기관에서 인증키를 폐기하는 것은 다르다. 기존 Git 이력에 실렸던 키는 과거 커밋에 남을 수 있으므로 서비스 측 폐기·재발급 여부를 별도 확인해야 한다. 외부 계정에서 폐기가 확인되지 않은 상태를 폐기 완료라고 기록하지 않는다. GitHub 저장소와 사용자가 제공한 최종 PPT는 최종 산출물 보관 대상으로 유지한다.

종료 절차는 최종 산출물 업로드와 원격 해시 확인, 예약 작업 제거, 호스트 프로세스·외부 전달 중지, Docker 컨테이너 자동 재시작 해제 및 엔진 종료, Docker 전용 WSL 배포판과 데이터 디스크 정리, 프로젝트 실행 원본·이전 사본·생성 임시파일 삭제 순서다. 실제 실행 결과는 별도 종료 점검 기록으로 보존한다. 본문의 절차 설명 자체를 모든 삭제가 성공했다는 증거로 사용하지 않는다.

## 21. 최종 PPT와 발표 작업물

최종 발표본은 사용자가 2026-12-22 직접 지정한 10팀_solar_believer_정기명_김수영.pptx다. 이 파일을 수정 없이 보존하며 해시로 원본 동일성을 확인한다. 기존 10team_solar_believer.pptx와 JSON은 이전 편집 작업물로 함께 보관한다. JSON과 사용자의 최종 PPT는 자동 동기화되지 않으므로 JSON을 다시 내보내 최종본을 덮어쓰지 않는다.

최종 PPT의 실제 슬라이드 수와 텍스트 색인은 뒤에 자동 추출했다. 도형·차트·이미지의 원본 표현은 PPTX 파일을 기준으로 하며 텍스트 추출만으로 차트 수치나 모든 시각 요소를 복원할 수는 없다. 발표 구성은 시스템·Docker·DB·FastAPI·API 자료·특성공학·모델·실제 예측·ESS·웹 흐름을 포괄한다.

## 22. 성과, 제약과 후속 연구에 남기는 기록

핵심 성과는 출처·수신시각·품질·모델 파일·동결 입력·시간별 예측·ESS 실행을 연결해 검토 가능한 체계를 만든 점이다. 단순 최고 점수 보고에 그치지 않고 품질 격리, 공통 모집단 재계산, 불채택 후보와 미완료 영역을 보존했다.

한계는 원천 단위·시간 계약의 불확실성, 장기 공백·좌표 미확보, 연구 중 반복 사용한 평가 기간, 사전 발행 예측 표본 부족, WAPE 목표 미달, 확률분포의 정규·독립 가정, 실제 정산·제어 부재다. Ver11의 가상 경사면·냉각·공간 문맥은 후속 검토 가설이며 완료 성과가 아니다.

다시 연구한다면 먼저 제공처에서 인증한 시간·단위·용량과 운영 상태를 확립하고, 실제 발행 예보를 사전 보관하며, 개발에 쓰지 않은 미래 기간을 동결해 평가해야 한다. ESS는 가격·예측 불확실성의 공동 검증과 실제 제약을 추가해야 한다. 이 항목은 후속 제안이며 종료 후 자동으로 연구를 계속하는 예약 작업은 만들지 않는다.

## 23. 읽는 순서와 근거 자료

최종 PPT로 전체 흐름을 파악한 뒤 본문 4~8장의 자료·품질·DB·특성 계약, 9~12장의 모델·평가·자동예측, 13~18장의 웹·API·ESS·검증을 읽으면 된다. 기술 부록은 종료 시 보존한 주요 문서 원문이며 저장소의 다른 설계·실험 문서는 전체 근거 색인에서 찾는다. 옛 문서의 당시 상태가 본문의 최신 기준보다 우선하지 않는다.
'''

def text(path):
    return (repo / path).read_text(encoding='utf-8-sig')

def safe(value):
    # Redact credential assignments and token-bearing URL query parameters in archival text.
    value = re.sub(r'(?im)^([^\n]*(?:api[_-]?key|servicekey|password|auth[_-]?token|client_secret)\s*[=:]\s*)["\']?[^\s\n"\']+["\']?', r'\1[REDACTED]', value)
    value = re.sub(r'(?i)((?:servicekey|apikey|api_key|authkey|token)=)[^&\s)"<>]+', r'\1[REDACTED]', value)
    return value

MAIN = MAIN.replace('## 4. 외부 API와 수집 대상', '![시스템 처리 흐름](system-flow.svg)\n\n## 4. 외부 API와 수집 대상')
MAIN = MAIN.replace('## 7. PostgreSQL 구조와 보존 설계', '![정제 전후 집계](../reports/generation_quality_v10/figures/cleaning_counts.png)\n\n## 7. PostgreSQL 구조와 보존 설계')
MAIN = MAIN.replace('## 14. FastAPI와 응답·요청의 책임', '![종료 전 웹 홈 화면](../presentations/assets/web-home.jpg)\n\n## 14. FastAPI와 응답·요청의 책임')
sections = [MAIN]
counts = json.loads(text('docs/presentations/assets/collection-counts-20261221.json'))
sections.append('\n## 24. 원천별 저장량 스냅샷\n\n기록 시각: 2026-12-20T15:57:39Z = 2026-12-21 00:57:39 KST. 행 수는 예보 회차와 리드 버전을 포함한다.\n\n| 자료 | 원천/모드 | 행 수 | 최초 UTC | 최종 UTC |\n|---|---|---:|---|---|')
for row in counts['observations']:
    sections.append(f"| {row['kind']} | {row['source']} | {row['rows']:,} | {row['first_at']} | {row['last_at']} |")
for row in counts['weather']:
    sections.append(f"| 기상 | {row['model']} / {row['mode']} | {row['rows']:,} | {row['first_at']} | {row['last_at']} |")

arch = json.loads(text('docs/reports/jma_gfs_latest_v10/fitted_architecture.json'))
sections.append('\n## 25. 최종 Ver10 전문가와 실제 설정\n\n출처: docs/reports/jma_gfs_latest_v10/fitted_architecture.json. 목록은 완료 구조에서 추출하며 후보 전체와 다르다.\n')
for model in arch:
    sections.append(f"### {model['version']}\n\n모델 SHA-256: {model.get('sha256', '')}\n")
    for expert in model.get('experts', []):
        spec = expert.get('spec', expert.get('params', {}))
        sections.append(f"- {expert.get('name', '전문가')}: " + json.dumps(spec, ensure_ascii=False, sort_keys=True))
    other = {k:v for k,v in model.items() if k not in ('experts','sha256') and not isinstance(v, (list,dict))}
    sections.append('\n결합 설정: ' + json.dumps(other, ensure_ascii=False))

routes=[]
for source in (repo/'backend/app').rglob('*.py'):
    try:
        tree=ast.parse(source.read_text(encoding='utf-8-sig'))
    except (SyntaxError,UnicodeError):
        continue
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in ('get','post','put','patch','delete','websocket') and dec.args and isinstance(dec.args[0],ast.Constant):
                routes.append((dec.func.attr.upper(),str(dec.args[0].value),str(source.relative_to(repo)).replace('\\','/'),node.name))
sections.append('\n## 26. HTTP 경로 색인\n\n소스의 라우트 데코레이터를 읽기 전용으로 추출했다. router prefix가 별도로 적용되는 파일은 아래 표의 경로에 접두어가 추가될 수 있다. 호환·과거 경로도 포함되며 현재 메뉴 노출이나 가동 상태를 뜻하지 않는다.\n\n| 메서드 | 경로 | 소스와 함수 |\n|---|---|---|')
for method,path,source,func in sorted(set(routes)):
    sections.append(f'| {method} | {path} | {source}: {func} |')

ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
slides=[]
with zipfile.ZipFile(args.ppt) as z:
    names=sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)),key=lambda n:int(re.search(r'slide(\d+)',n).group(1)))
    for n in names:
        root=ET.fromstring(z.read(n))
        paragraphs=[''.join(p.itertext()).strip() for p in []]
        paragraphs=[]
        for p in root.findall('.//a:p',ns):
            line=''.join(t.text or '' for t in p.findall('.//a:t',ns)).strip()
            if line: paragraphs.append(line)
        slides.append(paragraphs)
sections.append(f'\n## 27. 최종 PPT 텍스트 색인\n\n사용자 지정 최종본: {args.ppt.name}. 실제 슬라이드 {len(slides)}장. SHA-256: {hashlib.sha256(args.ppt.read_bytes()).hexdigest()}. 도형의 읽기 순서로 추출한 보조 색인이며 최종 시각 표현은 원본 PPTX를 기준으로 한다.\n')
for i,lines in enumerate(slides,1):
    sections.append(f'### 슬라이드 {i}\n\n'+'\n\n'.join(lines))

APPENDICES=[
 'docs/DB_STRUCTURE.md','docs/DB_UNIFIED_0011_20261213.md',
 'docs/COLLECTOR_SERVICES.md','docs/OPEN_METEO_COLLECTION.md',
 'docs/reports/generation_quality_v10/RESULTS.md','docs/GENERATION_DISPLAY_UNITS.md',
 'docs/MODEL_FAMILY_LINEAGE.md','docs/VER5_RESEARCH_DESIGN.md',
 'docs/VER6_RESEARCH_DESIGN.md','docs/VER7_RESEARCH_DESIGN.md',
 'docs/VER8_RESEARCH_DESIGN.md','docs/VER9_NEURAL_RESULTS.md',
 'docs/VER10_MODEL_STRUCTURE.md','docs/reports/jma_gfs_latest_v10/RESULTS.md',
 'docs/VER11_PHYSICS_DESIGN.md','docs/AUTO_FORECAST.md',
 'docs/MODEL_ANALYSIS.md','docs/ESS_SIMULATOR.md',
 'docs/FILE_GUIDE.md','docs/DB_REFACTOR_VALIDATION.md',
]
sections.append('\n## 기술 부록: 주요 설계·결과 원문\n\n아래는 저장소의 근거 자료를 출처별로 보존한 것이다. 과거 시점의 운영 설명·명령과 미완료 계획이 포함된다. 최신 구조 0011, 정상 공통 Ver10 비교 및 종료 상태에 관한 본문의 설명을 우선한다. 링크는 원문 경로를 식별하는 용도로 남겼다.\n')
for i,path in enumerate(APPENDICES,1):
    content=text(path)
    content=re.sub(r'(?m)^(#{1,6}) ',lambda m:'#'*(min(6,len(m[1])+2))+' ',content)
    sections.append(f'\n## 부록 {i}. {path}\n\n원문 출처: {path}\n\n'+content)

evidence=[]
for p in sorted((repo/'docs').rglob('*')):
    if p.is_file() and 'final' not in p.relative_to(repo/'docs').parts:
        evidence.append({'path':p.relative_to(repo).as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
manifest={'report_date':'2026-12-22','basis':'preserved repository files; no new live DB queries or retraining','final_ppt':{'filename':args.ppt.name,'slides':len(slides),'bytes':args.ppt.stat().st_size,'sha256':hashlib.sha256(args.ppt.read_bytes()).hexdigest()},'evidence':evidence,'http_route_count':len(set(routes))}
(out/'evidence_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
sections.append('\n## 전체 근거 문서 색인\n\n상세 바이트 수와 SHA-256은 evidence_manifest.json에 있다. 모든 docs 파일의 목록을 보존하며 원천 데이터·인증정보·가상환경은 포함하지 않는다.\n')
for row in evidence:
    if row['path'].endswith('.md'):
        sections.append('- '+row['path'])
md=safe('\n'.join(sections))
(out/'태양광신도_최종보고서.md').write_text(md,encoding='utf-8')

pdfmetrics.registerFont(TTFont('Malgun','C:/Windows/Fonts/malgun.ttf'))
pdfmetrics.registerFont(TTFont('MalgunBold','C:/Windows/Fonts/malgunbd.ttf'))
pdfmetrics.registerFontFamily('Malgun',normal='Malgun',bold='MalgunBold',italic='Malgun',boldItalic='MalgunBold')
navy=colors.HexColor('#17354A');teal=colors.HexColor('#0B7B82');gray=colors.HexColor('#536575');light=colors.HexColor('#EDF4F7')
diagram=Drawing(491,286)
for y,label in [(246,'발전사 5곳 · Open-Meteo GFS/JMA · KPX SMP'),(194,'기관별 수집기 · 원문 / 수신시각 / 호출 장부'),(142,'PostgreSQL 0011 | 7개 업무 영역')]:
    diagram.add(Rect(20,y,451,35,rx=5,fillColor=light,strokeColor=teal))
    diagram.add(String(245.5,y+13,label,fontName='MalgunBold',fontSize=9,textAnchor='middle',fillColor=navy))
for x,y,w,label in [(20,77,212,'호스트 학습 · 동결 입력 · 자동예측'),(259,77,212,'FastAPI · 조회 · ESS 계산'),(20,12,212,'버전 · 바이너리 · 24시간 예측 보관'),(259,12,212,'Nginx · React 웹 · 결과 확인')]:
    diagram.add(Rect(x,y,w,35,rx=5,fillColor=light,strokeColor=teal))
    diagram.add(String(x+w/2,y+13,label,fontName='MalgunBold',fontSize=8.2,textAnchor='middle',fillColor=navy))
for x,y1,y2 in [(245.5,246,229),(245.5,194,177),(126,142,112),(365,142,112),(126,77,47),(365,77,47)]:
    diagram.add(Line(x,y1,x,y2+4,strokeColor=teal))
    diagram.add(Polygon([x-3,y2+6,x+3,y2+6,x,y2],fillColor=teal,strokeColor=teal))
renderSVG.drawToFile(diagram,str(out/'system-flow.svg'))
styles={
 'body':ParagraphStyle('body',fontName='Malgun',fontSize=9.2,leading=15.5,wordWrap='CJK',spaceAfter=7,textColor=navy),
 'h1':ParagraphStyle('h1',fontName='MalgunBold',fontSize=25,leading=36,wordWrap='CJK',spaceAfter=20,textColor=navy),
 'h2':ParagraphStyle('h2',fontName='MalgunBold',fontSize=15,leading=23,wordWrap='CJK',spaceBefore=12,spaceAfter=12,textColor=teal,keepWithNext=True),
 'h3':ParagraphStyle('h3',fontName='MalgunBold',fontSize=11,leading=17,wordWrap='CJK',spaceBefore=9,spaceAfter=7,textColor=navy,keepWithNext=True),
 'code':ParagraphStyle('code',fontName='Malgun',fontSize=7.2,leading=11,wordWrap='CJK',spaceAfter=5,textColor=gray,backColor=light),
 'cell':ParagraphStyle('cell',fontName='Malgun',fontSize=7.4,leading=11.5,wordWrap='CJK',textColor=navy),
 'th':ParagraphStyle('th',fontName='MalgunBold',fontSize=7.5,leading=12,wordWrap='CJK',textColor=colors.white),
}
def inline(s):
    s=escape(s)
    s=re.sub(r'!\[([^\]]*)\]\(([^)]*)\)',r'[그림: \1 / \2]',s)
    s=re.sub(r'\[([^\]]+)\]\(([^)]*)\)',r'\1 (\2)',s)
    s=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',s)
    return s.replace('`','')
story=[]
toc=TableOfContents()
toc.levelStyles=[ParagraphStyle('toc',fontName='Malgun',fontSize=8.5,leading=15,wordWrap='CJK',leftIndent=0,firstLineIndent=0,textColor=navy,spaceBefore=3)]
toc_inserted=False
def para(s,style='body'):
    return Paragraph(inline(s),styles[style])

lines=md.splitlines();i=0;in_code=False
while i<len(lines):
    line=lines[i].strip()
    if line.startswith('```'):
        in_code=not in_code;i+=1;continue
    if not line:
        i+=1;continue
    if in_code:
        # Long source-code lines are wrapped in a proportional CJK-capable font.
        story.append(para(line,'code'));i+=1;continue
    if line.startswith('!['):
        match=re.fullmatch(r'!\[([^\]]*)\]\(([^)]+)\)',line)
        if match:
            label,path=match.groups()
            if path=='system-flow.svg':story.append(diagram)
            else:
                image_path=(out/path).resolve()
                if image_path.exists():
                    im=Image(str(image_path)); factor=min(491/im.imageWidth,280/im.imageHeight)
                    im.drawWidth=im.imageWidth*factor;im.drawHeight=im.imageHeight*factor;story.append(im)
            story.append(para(label,'code'));i+=1;continue
    if line.startswith('|'):
        rows=[]
        while i<len(lines) and lines[i].strip().startswith('|'):
            cells=[x.strip() for x in lines[i].strip().strip('|').split('|')]
            if not all(re.fullmatch(r'[:\- ]+',x or '-') for x in cells):rows.append(cells)
            i+=1
        n=max(len(r) for r in rows)
        normalized=[r+['']*(n-len(r)) for r in rows]
        widths=[491/n]*n
        if n==2:widths=[125,366]
        if n==3:widths=[76,192,223]
        if n==5:widths=[48,115,58,135,135]
        data=[[para(x,'th' if k==0 else 'cell') for x in r] for k,r in enumerate(normalized)]
        table=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,light]),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),('LINEBELOW',(0,0),(-1,0),.6,teal)]))
        story.extend([table,Spacer(1,9)]);continue
    if line.startswith('# '):story.extend([para(line[2:],'h1'),Spacer(1,12)]);i+=1;continue
    if line.startswith('## '):
        if not toc_inserted:
            story.extend([PageBreak(),para('차례','h1'),toc]);toc_inserted=True
        if story:story.append(PageBreak())
        story.append(para(line[3:],'h2'))
        i+=1;continue
    if line.startswith('###'):
        story.append(para(line.lstrip('# '),'h3'));i+=1;continue
    paragraph=[line];i+=1
    while i<len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(('#','|','```','- ')):
        paragraph.append(lines[i].strip());i+=1
    story.append(para(' '.join(paragraph)))

def footer(c,doc):
    c.saveState();c.setFont('Malgun',7.5);c.setFillColor(gray)
    c.drawString(52,29,'SOLAR BELIEVER | 최종 보고서 | 2026-12-22')
    c.drawRightString(543,29,str(doc.page));c.setStrokeColor(colors.HexColor('#DAE5E9'));c.line(52,44,543,44);c.restoreState()
class ReportDocument(SimpleDocTemplate):
    def afterFlowable(self,flowable):
        if isinstance(flowable,Paragraph) and flowable.style.name=='h2':
            label=flowable.getPlainText();key='heading-'+str(self.page)
            self.canv.bookmarkPage(key);self.canv.addOutlineEntry(label,key,level=0,closed=False)
            self.notify('TOCEntry',(0,label,self.page,key))
pdf=out/'태양광신도_최종보고서.pdf'
doc=ReportDocument(str(pdf),pagesize=(595.28,841.89),leftMargin=52,rightMargin=52,topMargin=45,bottomMargin=60,title='태양광신도 Solar Believer 최종 보고서',author='10팀 정기명 · 김수영 / 프로젝트 기록 종합')
doc.multiBuild(story,onFirstPage=footer,onLaterPages=footer)
print(json.dumps({'pdf':str(pdf),'markdown_chars':len(md),'source_files':len(evidence),'slides':len(slides),'routes':len(set(routes))},ensure_ascii=False))
