import React, { useEffect, useState } from "react";
import { fmt } from "./WorkspaceShared";

export default function Pagination({ page, size, total = 0, onPage, loading = false }) {
  const pages = Math.max(1, Math.ceil(total / size));
  const current = Math.min(page, pages - 1);
  const [destination, setDestination] = useState(String(current + 1));
  useEffect(() => setDestination(String(current + 1)), [current]);
  const start = Math.max(0, Math.min(current - 2, pages - 5));
  return <nav className="pagination" aria-label="목록 페이지">
    <span>총 {fmt(total, 0)}건 · {current + 1}/{pages}페이지</span>
    <button className="button secondary" disabled={!current || loading} onClick={() => onPage(0)}>처음</button>
    <button className="button secondary" disabled={!current || loading} onClick={() => onPage(current - 1)}>이전</button>
    {Array.from({length: Math.min(5, pages)}, (_, i) => start + i).map(p => <button className="button secondary" aria-current={p === current ? "page" : undefined} disabled={loading} key={p} onClick={() => onPage(p)}>{p + 1}</button>)}
    <button className="button secondary" disabled={current >= pages - 1 || loading} onClick={() => onPage(current + 1)}>다음</button>
    <button className="button secondary" disabled={current >= pages - 1 || loading} onClick={() => onPage(pages - 1)}>마지막</button>
    <form className="pagination-jump" onSubmit={e => {
      e.preventDefault();
      const target = Number(destination);
      if (!loading && Number.isInteger(target) && target >= 1 && target <= pages) onPage(target - 1);
    }}>
      <label>페이지 <input aria-label="이동할 페이지 번호" type="number" min="1" max={pages} step="1" required value={destination} disabled={loading} onChange={e => setDestination(e.target.value)} /></label>
      <button className="button secondary" type="submit" disabled={loading}>이동</button>
    </form>
  </nav>;
}
