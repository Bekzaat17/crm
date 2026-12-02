"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Search } from "lucide-react";
import { api } from "@/lib/api";
import type { SearchResult } from "@/lib/types";
import { useCompany } from "./company-context";

/** Поиск по ФИО и телефону клиента и родственников из любого раздела. */
export function GlobalSearch() {
  const { root, base } = useCompany();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (query.trim().length < 2) {
      setResults(null);
      return;
    }
    let active = true;
    const timer = setTimeout(() => {
      api<{ items: SearchResult[] }>(
        `${root}/search?q=${encodeURIComponent(query)}`,
      )
        .then((data) => active && setResults(data.items))
        .catch(() => active && setResults([]));
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [root, query]);
  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const done = () => {
    setOpen(false);
    setQuery("");
  };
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
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      />
      {open && results && (
        <div className="search-results" role="listbox" aria-label="Найдено">
          {results.length ? (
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
