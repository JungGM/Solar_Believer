import React, { useEffect, useState } from "react";
import { day } from "./WorkspaceShared";

export const FIRST_QUERY_DATE = "2022-01-01";
export function clampQueryDate(value, max = day()) {
  return value < FIRST_QUERY_DATE ? FIRST_QUERY_DATE : value > max ? max : value;
}
export default function DateNavigator({value,onChange,label,id,max = day(),referenceDate,allowEmpty = false}) {
  const [draft,setDraft] = useState(value || "");
  useEffect(() => setDraft(value || ""),[value]);
  const anchor = clampQueryDate(value || referenceDate || max,max);
  function shift(amount) {
    const date = new Date(`${anchor}T00:00:00Z`);
    date.setUTCDate(date.getUTCDate()+amount);
    onChange(clampQueryDate(date.toISOString().slice(0,10),max));
  }
  function changed(event) {
    setDraft(event.currentTarget.value);
    if (event.currentTarget.validity.valid && (event.currentTarget.value || allowEmpty)) onChange(event.currentTarget.value);
  }
  return <div className="date-navigator" role="group" aria-label={`${label} 날짜 이동`}>
    <button type="button" className="button secondary" aria-label={`${label} 이전 날`} disabled={anchor <= FIRST_QUERY_DATE} onClick={() => shift(-1)}>‹</button>
    <input id={id} aria-label={label} type="date" min={FIRST_QUERY_DATE} max={max} required={!allowEmpty} value={draft} onInput={changed} onChange={changed} onBlur={event => {if(!event.currentTarget.validity.valid) setDraft(value || "");}}/>
    <button type="button" className="button secondary" aria-label={`${label} 다음 날`} disabled={anchor >= max} onClick={() => shift(1)}>›</button>
  </div>;
}
