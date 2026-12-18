"use client";
import { useSearchParams } from "next/navigation";
import { updateFilters } from "@/lib/use-url-query";

export function usePageNumber() {
  const n = Number(useSearchParams().get("page"));
  return Number.isInteger(n) && n > 0 && n <= 100000 ? n : 1;
}

export function PageControls({
  page,
  more,
  total,
  onPage,
}: {
  onPage?: (page: number) => void;
  page: number;
  more: boolean;
  total: number;
}) {
  if (page === 1 && !more) return null;
  function go(n: number) {
    if (onPage) {
      onPage(n);
      return;
    }
    updateFilters({ page: n === 1 ? "" : String(n) });
    window.scrollTo(0, 0);
  }
  return (
    <nav className="page-controls" aria-label="Страницы списка">
      <button
        className="button secondary"
        disabled={page === 1}
        onClick={() => go(page - 1)}
      >
        Назад
      </button>
      <span className="small">
        Стр. {page} · Всего {total}
      </span>
      <button
        className="button secondary"
        disabled={!more}
        onClick={() => go(page + 1)}
      >
        Далее
      </button>
    </nav>
  );
}
