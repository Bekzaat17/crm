"use client";
import { useState } from "react";
import Link from "next/link";
import { ArrowRight, Plus, Search, UserRound } from "lucide-react";
import type { ClientRecord } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import type { Page } from "@/lib/types";
import { PageControls, usePageNumber } from "@/components/ui/page-controls";
import { useSearchParams } from "next/navigation";
import { updateFilters, useUrlQuery } from "@/lib/use-url-query";
import { EmptyState, ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { NewClientDialog } from "./new-client-dialog";

export function ClientsList() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const search = useUrlQuery("q");
  const hidden = useSearchParams().get("hidden") === "1";
  const query = search.value;
  const [creating, setCreating] = useState(false);
  const page = usePageNumber();
  const list = useResource<Page<ClientRecord>>(
    `${root}/clients?q=${encodeURIComponent(query)}&hidden=${hidden ? 1 : 0}&page=${page}`,
  );
  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Клиенты"}
        description={item?.description}
        actions={
          <button className="button primary" onClick={() => setCreating(true)}>
            <Plus size={16} /> Добавить клиента
          </button>
        }
      />
      <section className="sales-workspace">
        <div className="sales-toolbar">
          <form className="sales-search" onSubmit={(e) => e.preventDefault()}>
            <Search size={17} />
            <label className="sr-only" htmlFor="client-search">
              Поиск клиентов
            </label>
            <input
              id="client-search"
              placeholder="Клиент или родственник"
              value={search.draft}
              onChange={(e) => search.setDraft(e.target.value)}
            />
          </form>
          <label className="confirmation-check">
            <input
              type="checkbox"
              checked={hidden}
              onChange={(e) =>
                updateFilters({ hidden: e.target.checked ? "1" : "" })
              }
            />{" "}
            Скрытые мной
          </label>
          <span className="muted small">Всего: {list.data?.total ?? "…"}</span>
        </div>
        <ErrorAlert message={list.error} onRetry={list.reload} />
        {list.error ? null : list.loading || !list.data ? (
          <LoadingState />
        ) : (
          <div className="card table-card clients-table">
            {list.data.items.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Клиент</th>
                      <th>Телефон</th>
                      <th>Город</th>
                      <th>
                        <span className="sr-only">Карточка</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.data.items.map((c) => (
                      <tr key={c.id}>
                        <td>
                          <div className="member-cell">
                            <span className="avatar light-avatar">
                              {c.name[0]}
                            </span>
                            <Link
                              className="client-name"
                              href={`${base}/clients/${c.id}`}
                            >
                              {c.name}
                            </Link>
                          </div>
                        </td>
                        <td>{c.phone || "—"}</td>
                        <td data-empty={!c.city}>{c.city || "—"}</td>
                        <td>
                          <Link
                            className="text-button"
                            href={`${base}/clients/${c.id}`}
                          >
                            Открыть <ArrowRight size={14} />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState
                icon={<UserRound size={30} />}
                title={
                  hidden && !query
                    ? "Нет скрытых клиентов"
                    : query
                      ? "Ничего не найдено"
                      : "Пока нет клиентов"
                }
                text={
                  hidden && !query
                    ? "Здесь появятся карточки, которые вы убрали из своего списка."
                    : query
                      ? "Проверьте имя или номер телефона."
                      : "Создайте карточку клиента, затем добавьте его первое обращение."
                }
              />
            )}
          </div>
        )}
        {list.data && !list.loading && (
          <PageControls
            page={page}
            more={list.data.has_more}
            total={list.data.total}
          />
        )}
      </section>
      {creating && <NewClientDialog onClose={() => setCreating(false)} />}
    </>
  );
}
