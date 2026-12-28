"use client";
import { useState } from "react";
import Link from "next/link";
import { formatDate, todayInput } from "@/lib/format";
import type { AftercareCase, AftercareStatus } from "@/lib/types";
import { usePagedList } from "@/lib/use-paged-list";
import { ErrorAlert, LoadingState, LoadMore } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";

const FILTERS: [AftercareStatus | "all", string][] = [
  ["active", "Сопровождаются"],
  ["relapse", "Срыв"],
  ["completed", "Завершено"],
  ["lost", "Связь потеряна"],
  ["all", "Все"],
];

type Counts = Partial<Record<AftercareStatus | "referrals", number>>;

function Tiles({ counts }: { counts: Counts }) {
  const tiles: [string, number | undefined, string][] = [
    ["Сопровождаются", counts.active, "Плановые звонки идут"],
    ["Срывы", counts.relapse, "Открыто повторное поступление"],
    ["Завершили год", counts.completed, "План пройден"],
    ["Рекомендации", counts.referrals, "Обращения от выпускников за год"],
  ];
  return (
    <div className="kpi-grid">
      {tiles.map(([label, value, hint]) => (
        <article className="card kpi" key={label}>
          <span>{label}</span>
          <strong>{value ?? 0}</strong>
          <small className="muted">{hint}</small>
        </article>
      ))}
    </div>
  );
}

export function AftercarePage() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const [status, setStatus] = useState<AftercareStatus | "all">("active");
  const cases = usePagedList<AftercareCase>(`${root}/aftercare`, { status });
  const today = todayInput();
  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Сопровождение"}
        description={item?.description}
      />
      <Tiles counts={cases.counts as Counts} />
      <div className="sales-toolbar aftercare-filters">
        <label className="sr-only" htmlFor="aftercare-status">
          Статус сопровождения
        </label>
        <select
          id="aftercare-status"
          value={status}
          onChange={(e) => setStatus(e.target.value as AftercareStatus | "all")}
        >
          {FILTERS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <span className="small muted">Выпускников: {cases.total}</span>
      </div>
      <p className="sales-hint muted small">
        Выписку отмечают в карточке обращения на этапе «Поступил». Звонки
        выпускникам появляются и в «Задачах».
      </p>
      <ErrorAlert message={cases.error} onRetry={cases.reload} />
      {cases.loading && !cases.items.length ? (
        <LoadingState />
      ) : !cases.items.length ? (
        <div className="card empty-state">
          <h3>
            {status === "all"
              ? "Выпускников пока нет"
              : "Нет выпускников с выбранным статусом"}
          </h3>
          {status === "all" ? (
            <p>Отметьте выписку в карточке поступившего клиента.</p>
          ) : (
            <button
              type="button"
              className="text-button"
              onClick={() => setStatus("all")}
            >
              Показать всех выпускников
            </button>
          )}
        </div>
      ) : (
        <div className="card">
          {cases.items.map((c) => {
            const next = c.next_checkin;
            const overdue = next && next.due_on < today;
            return (
              <Link
                key={c.id}
                className="client-lead aftercare-row"
                href={`${base}/leads/${c.lead_id}#aftercare`}
              >
                <strong>{c.client_name}</strong>
                <span className="small muted">
                  Выписан {formatDate(c.discharged_on)} · {c.assignee_name}
                </span>
                <span className={overdue ? "overdue small" : "small"}>
                  {next
                    ? `${next.label}: ${formatDate(next.due_on)}${overdue ? " — просрочен" : ""}`
                    : c.status_label}
                </span>
              </Link>
            );
          })}
        </div>
      )}
      <LoadMore
        visible={cases.hasMore}
        loading={cases.loading}
        onClick={cases.loadMore}
        label="Загрузить ещё"
      />
    </>
  );
}
