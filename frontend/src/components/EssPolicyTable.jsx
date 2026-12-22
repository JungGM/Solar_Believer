import React, { useState } from "react";
import { Panel, fmt } from "./WorkspaceShared";
import { generationPolicyMatrix, generationPolicyRows } from "./essPolicy";

const hour = h => `${String(h).padStart(2,"0")}:00`;
const action = r => r.charge_kwh > 1e-8 ? "충전" : r.discharge_kwh > 1e-8 ? "방전" : "대기";
const color = r => r.charge_kwh > 1e-8 ? "charge" : r.discharge_kwh > 1e-8 ? "discharge" : "idle";

export default function EssPolicyTable({ result, path, onDownload }) {
  const [mode,setMode] = useState("observed");
  const [intervals,setIntervals] = useState(4);
  const matrix = generationPolicyMatrix(path,intervals);
  const isActual = path === result.actual;
  return <Panel title="실측 발전량별 행동 정책표" action={<button className="button secondary" disabled={!matrix.rows.length} onClick={() => onDownload("ess-observed-generation-policy.csv",generationPolicyRows(path))}>전체 정책표 CSV</button>}>
    <div className="ess-policy-controls"><div className="ess-tabs" role="group" aria-label="정책표 보기">
      <button className={`button ${mode === "observed" ? "" : "secondary"}`} onClick={() => setMode("observed")}>실측 발전량별 행동</button>
      <button className={`button ${mode === "plan" ? "" : "secondary"}`} onClick={() => setMode("plan")}>시간별 실행 계획</button>
    </div>{mode === "observed" && <label>실측 발전량 구간<select aria-label="실측 발전량 구간" value={intervals} onChange={e => setIntervals(Number(e.target.value))}><option value={4}>5개 상태</option><option value={8}>9개 상태</option></select></label>}</div>
    <p className="workspace-note">발전량 예측 → 확률분포 → SDP 정책 계산 → 해당 시간의 실측 발전량을 확인한 뒤 충전·방전·대기 결정</p>
    {mode === "observed" ? <>
      <p className="workspace-note">행은 시간, 열은 들어온 실측 발전량(kWh), 각 칸은 해당 발전량에서의 충전·방전·대기입니다. {isActual ? "실측 경로" : "예측 경로"}의 시간 시작 저장량을 기준으로 계산합니다.</p>
      <p className="workspace-note">발전량 범위는 0부터 하루 예측분포의 최대 대표값까지입니다. 각 열은 실측 입력을 달리한 조건부 행동이며 확률이나 연속 실행 경로가 아닙니다.</p>
      {matrix.rows.length ? <div className="table-wrap ess-policy-matrix"><table><thead><tr><th>시간</th><th>SMP 원/kWh</th><th>시작 저장량</th>{matrix.levels.map(level => <th key={level}>실측 {fmt(level,2)} kWh</th>)}</tr></thead><tbody>
        {matrix.rows.map(row => <tr key={row.hour_index}><th>{hour(row.hour_index)}</th><td>{fmt(row.price_krw_kwh,2)}</td><td>{fmt(row.start_energy_kwh,2)} kWh<small className="ess-cell-note">SOC {fmt(row.start_soc_pct,2)}%</small></td>{row.cells.map((cell,i) => <td key={i}>{cell ? <span className={`ess-action ${color(cell)}`}>{action(cell)}{action(cell) !== "대기" && <small>{fmt(cell.charge_kwh || cell.discharge_kwh,2)} kWh</small>}</span> : <span className="ess-action unavailable">계산 없음</span>}</td>)}</tr>)}
      </tbody></table></div> : <p role="status">이전 계산 결과에는 실측량별 정책표가 없습니다. 운영 수익을 다시 계산해 주세요.</p>}
    </> : <>
      <p className="workspace-note">선택한 경로에서 시간별로 선택한 행동과 저장량입니다.</p>
      <div className="table-wrap ess-policy-matrix"><table><thead><tr><th>시간</th><th>SMP 원/kWh</th><th>발전량 kWh</th><th>시작 SOC</th><th>행동</th><th>충전 kWh</th><th>방전 kWh</th><th>종료 SOC</th><th>즉시 판매 대비 원</th></tr></thead><tbody>{path.series.map((row,i) => <tr key={row.hour_index}><th>{hour(row.hour_index)}</th><td>{fmt(row.price_krw_kwh,2)}</td><td>{fmt(row.generation_kwh,2)}</td><td>{fmt(i ? path.series[i-1].soc_pct : path.initial_soc_pct,2)}%</td><td><span className={`ess-action ${color(row)}`}>{action(row)}</span></td><td>{fmt(row.charge_kwh,2)}</td><td>{fmt(row.discharge_kwh,2)}</td><td>{fmt(row.soc_pct,2)}%</td><td>{fmt(row.ess_net_krw-row.immediate_revenue_krw,2)}</td></tr>)}</tbody></table></div>
    </>}
    <p className="workspace-note">태양광 발전량·출력·저장량의 한도 안에서 행동하며 마지막 시간에는 최소 SOC로 돌아옵니다.</p>
  </Panel>;
}
