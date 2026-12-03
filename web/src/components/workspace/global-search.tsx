"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Search } from "lucide-react";
import type { SearchResult } from "@/lib/types";
import { useDismiss } from "@/lib/use-dismiss";
import { useResource } from "@/lib/use-resource";
import { useCompany } from "./company-context";

const MIN_LENGTH = 2;

/** Поиск по ФИО и телефону клиента и родственников из любого раздела. */
export function GlobalSearch() {
  const { root, base } = useCompany();
  const [query, setQuery] = useState("");
  // Запрос уходит после паузы в наборе, а не на каждую букву.
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const search = useResource<{ items: SearchResult[] }>(
    term.length >= MIN_LENGTH
      ? `${root}/search?q=${encodeURIComponent(term)}`
      : null,
  );
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, () => setOpen(false));
  const done = () => {
    setOpen(false);
    setQuery("");
  };
  const active = term.length >= MIN_LENGTH;
  const results = active ? search.data?.items : undefined;
  const error = active ? search.error : "";
  const shown = open && (results || error);
  return (
    <div className="global-search" ref={box}>
      <Search size={16} aria-hidden />
      <label className="sr-only" htmlFor="global-search">
        Поиск по ФИО и телефону
      </label>
      <input
        id="global-search"
        type="search"
        value={query}
        placeholder="Поиск: ФИО или телефон"
        autoComplete="off"
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
      />
      {shown && (
        <div className="search-results" role="listbox" aria-label="Найдено">
          {error ? (
            <p className="small danger-text">{error}</p>
          ) : results?.length ? (
            results.map((client) => (
              <div key={client.id} className="search-result">
                <Link href={`${base}/clients/${client.id}`} onClick={done}>
                  <strong>{client.name}</strong>
                  {client.phone && (
                    <span className="small muted"> · {client.phone}</span>
                  )}
                </Link>
                {client.leads.map((lead) => (
                  <Link
                    key={lead.id}
                    className="search-lead small"
                    href={`${base}/leads/${lead.id}`}
                    onClick={done}
                  >
                    {lead.title} · {lead.stage}
                  </Link>
                ))}
              </div>
            ))
          ) : (
            <p className="small muted">Ничего не найдено.</p>
          )}
        </div>
      )}
    </div>
  );
}
