"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

/** Фильтры обновляем вместе, чтобы не оставить номер страницы от прежней выборки. */
export function updateFilters(changes: Record<string, string>) {
  const url = new URL(window.location.href);
  url.searchParams.delete("page");
  for (const [key, value] of Object.entries(changes)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  window.history.replaceState(null, "", url);
}

export function useUrlQuery(name: string, delay = 250) {
  const value = useSearchParams().get(name) || "";
  const [draft, setDraft] = useState(value);
  const [previous, setPrevious] = useState(value);
  if (value !== previous) {
    setPrevious(value);
    setDraft(value);
  }
  useEffect(() => {
    if (draft === value) return;
    const timer = setTimeout(() => updateFilters({ [name]: draft }), delay);
    return () => clearTimeout(timer);
  }, [name, draft, value, delay]);
  return { value, draft, setDraft };
}
