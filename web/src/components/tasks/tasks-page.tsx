"use client";
import { useSearchParams } from "next/navigation";
import { updateFilters } from "@/lib/use-url-query";
import { useState } from "react";
import type { PipelineMeta } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { Segmented } from "@/components/ui/segmented";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { TaskCalendar } from "./task-calendar";
import { TaskList } from "./task-list";

const FILTERS = [
  ["open", "Открытые"],
  ["overdue", "Просроченные"],
  ["today", "До конца дня"],
  ["contacts", "Связаться сегодня"],
  ["cancelled", "Отменённые"],
  ["completed", "Выполненные"],
  ["all", "Все задачи"],
];

const VIEWS = [
  { value: "list", label: "Список" },
  { value: "week", label: "Неделя" },
] as const;

type View = (typeof VIEWS)[number]["value"];

export function TasksPage() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const [view, setView] = useState<View>("list");
  const params = useSearchParams();
  const status =
    FILTERS.find(([id]) => id === params.get("status"))?.[0] || "open";
  const mine = params.get("mine") === "1";
  const [kind, setKind] = useState("");
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);

  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Задачи"}
        description={item?.description}
      />
      <div className="sales-toolbar">
        <Segmented
          label="Вид списка"
          options={VIEWS}
          value={view}
          onChange={setView}
        />
        {view === "list" && (
          <select
            aria-label="Фильтр задач"
            value={status}
            onChange={(e) => updateFilters({ status: e.target.value })}
          >
            {FILTERS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        )}
        {meta.data?.can_assign && (
          <label className="mine-filter">
            <input
              type="checkbox"
              checked={mine}
              onChange={(e) =>
                updateFilters({ mine: e.target.checked ? "1" : "" })
              }
            />
            Только мои
          </label>
        )}
        {(view === "week" || status !== "contacts") && (
          <select
            aria-label="Вид задачи"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="">Все виды</option>
            {meta.data?.task_kinds.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        )}
      </div>
      <ErrorAlert message={meta.error} onRetry={meta.reload} />
      {view === "list" ? (
        // Новый фильтр — новый список: сбрасывает страницы и черновики.
        <TaskList
          key={`${status}-${kind}-${mine}`}
          mine={mine}
          root={root}
          base={base}
          status={status}
          kind={kind}
          kinds={meta.data?.task_kinds || []}
        />
      ) : (
        <>
          <p className="sales-hint muted small">
            Неделя по дням с адресом и составом выезда. Нажмите на задачу, чтобы
            открыть обращение.
          </p>
          <TaskCalendar mine={mine} root={root} base={base} kind={kind} />
        </>
      )}
    </>
  );
}
