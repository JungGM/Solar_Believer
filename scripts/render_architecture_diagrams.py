"""Render the two repository architecture figures as standalone SVG, without network services."""

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "architecture"
FONT = "Malgun Gothic, Apple SD Gothic Neo, Noto Sans KR, Arial, sans-serif"


def text(x, y, value, size=20, color="#334155", weight=400):
    return f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(value)}</text>'


def box(x, y, w, h, title, lines, color="#2563eb"):
    result = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="white" stroke="#cbd5e1" stroke-width="2"/>'
    result += f'<rect x="{x}" y="{y}" width="{w}" height="8" rx="4" fill="{color}"/>'
    result += text(x + 22, y + 45, title, 23, color, 700)
    for i, line in enumerate(lines):
        result += text(x + 22, y + 83 + 31 * i, line, 18)
    return result


def arrow(points, color="#64748b", dashed=False):
    return (
        f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3" marker-end="url(#arrow)"'
        + (' stroke-dasharray="8 6"' if dashed else "")
        + "/>"
    )


def save(name, w, h, body, title, description):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc">
<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>
<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8" fill="#64748b"/></marker></defs>
<rect width="100%" height="100%" fill="#f1f5f9"/>{body}</svg>'''
    (OUT / (name + ".svg")).write_text(svg, encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    b = text(45, 55, "Solar Believer · DB 전체 영역 구조", 31, "#0f172a", 700)
    b += text(45, 90, "0011 · API는 api에, 학습과 모델은 model에 · 2026-12-13", 19)
    b += box(
        45,
        120,
        1170,
        115,
        "PostgreSQL",
        ["7개 업무 스키마 + public(DB 버전) · 기상청 제외 · 원본과 기존 데이터 보존"],
        "#0f172a",
    )
    cards = [
        (
            45,
            275,
            570,
            260,
            "api · 모든 외부 수집 데이터",
            [
                "발전소 · 위치 · 용량 · 원천 자원",
                "발전 실측 · SMP · GFS/JMA 기상예보",
                "API 요청 · 응답 원문 · 수집 이력",
                "collection_streams: 기관 / 수집 방식",
                "raw_* 통합 테이블 + 스트림 파티션",
            ],
            "#2563eb",
        ),
        (
            645,
            275,
            570,
            260,
            "model · 모델과 학습",
            [
                "model_training_runs · 학습 실행",
                "model_versions · 모델 버전",
                "model_artifact_blobs · 모델 파일",
                "model_analysis_* · 분석",
                "forecast_lab_* · 모델 실험/평가",
            ],
            "#7c3aed",
        ),
        (
            45,
            565,
            570,
            230,
            "prediction · 예측과 검증",
            [
                "forecast_auto_* · 자동 예측",
                "predictions · 운영 예측",
                "distributions · 보정/확률분포 스냅샷",
                "actual_comparisons · 실측 비교",
            ],
            "#0891b2",
        ),
        (
            645,
            565,
            570,
            230,
            "ess · 배터리 운영 계산",
            [
                "optimization_runs · SDP 계산/설정/상태",
                "dispatch_steps · 충전/방전/SOC",
                "실측 연속성으로 대상 발전소 제한",
                "성공한 계산만 결과와 함께 확정",
            ],
            "#059669",
        ),
        (
            45,
            825,
            370,
            230,
            "settlement · 정산",
            ["settlements · 정산", "vpp_portfolios", "vpp_memberships", "vpp_settlements"],
            "#d97706",
        ),
        (
            445,
            825,
            370,
            230,
            "system · 시스템 운영",
            [
                "ops_job_runs · 작업",
                "ops_collector_state · 상태",
                "ops_ingestion_history · 이력",
                "demo_observations · 데모",
            ],
            "#475569",
        ),
        (
            845,
            825,
            370,
            230,
            "web · 화면 배포",
            ["web_assets", "HTML · JavaScript · CSS", "DB에 저장한 배포 파일", "업무 데이터는 각 영역 참조"],
            "#db2777",
        ),
    ]
    b += arrow("630,235 630,255")
    for card in cards:
        b += box(*card)
    b += text(45, 1100, "실제 SQL 객체 기준 · 하위 테이블의 기존 이름은 조회/수집 계약을 보존합니다.", 18)
    save(
        "database-domains",
        1260,
        1140,
        b,
        "DB 전체 영역 구조",
        "api, model, prediction, ess, settlement, system, web의 실제 데이터 소유 영역",
    )
    b = text(45, 55, "Solar Believer · 데이터 처리 흐름", 31, "#0f172a", 700)
    b += text(45, 90, "수집 → 학습 → 예측/확률분포 → ESS SDP → 정산 · 실제 연결과 계산 상태", 19)
    b += box(
        45,
        145,
        280,
        205,
        "api · 수집",
        ["실측 · 날씨 · SMP", "발전소 · 위치 · 용량", "원본/요청 이력 보존"],
        "#2563eb",
    )
    b += box(
        385, 145, 280, 205, "model · 학습", ["학습 실행 · 실험", "모델 버전 · 파일", "평가와 검증"], "#7c3aed"
    )
    b += box(
        725,
        145,
        330,
        205,
        "prediction · 예측",
        ["입력/모델 버전 고정", "발전량 예측", "보정된 확률분포"],
        "#0891b2",
    )
    b += box(
        1115,
        145,
        310,
        205,
        "ess · SDP",
        ["지속 실측 발전소만", "충전 · 방전 · SOC", "계산 상태와 결과 저장"],
        "#059669",
    )
    b += arrow("325,245 385,245") + arrow("665,245 725,245") + arrow("1055,245 1115,245")
    b += box(1115, 450, 310, 170, "settlement · 정산", ["수익 · 정산 · VPP", "기존 정산 경로"], "#d97706")
    b += arrow("1270,350 1270,450", dashed=True)
    b += text(1080, 402, "ESS 수익의 정산 연결은 후속", 16)
    b += box(
        385,
        450,
        670,
        170,
        "prediction · 예측/실측 비교",
        ["실측 대비 예측 오차 · 분포 범위와 실제값 비교", "분포/비교 스냅샷을 계산 실행과 함께 저장"],
        "#0891b2",
    )
    b += arrow("185,350 185,530 385,530")
    b += arrow("890,350 890,450")
    b += arrow("720,450 720,405 820,405 820,350", dashed=True)
    b += text(425, 402, "과거 오차 기반 분포 보정", 16)
    b += box(
        45,
        690,
        1380,
        170,
        "system · 작업 상태 / web · 결과 화면",
        [
            "running: 계산 중 → completed: 결과 전체 확정 / failed: 확정 결과 없음",
            "확률분포/SDP는 가정에 따른 시뮬레이션이며 실제 장치 제어 명령이 아닙니다.",
        ],
        "#475569",
    )
    b += text(45, 905, "실선: 데이터 사용/저장 흐름 · 점선: 보정 개념 또는 후속 연결(라벨 참조)", 18)
    save(
        "data-flow",
        1470,
        950,
        b,
        "데이터 처리 흐름",
        "API 데이터, 모델, 예측/분포, ESS SDP와 실측 비교 흐름. 정산 자동 연계는 후속 범위.",
    )


if __name__ == "__main__":
    main()
