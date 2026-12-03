"use client";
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
  const [status, setStatus] = useState("open");
  const [kind, setKind] = useState("");
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const switchView = (next: View) => {
    setView(next);
    // Неделя чаще всего нужна для выездов за пациентом.
    if (next === "week" && !kind) setKind("visit");
  };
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
          onChange={switchView}
        />
        {view === "list" && (
          <select
            aria-label="Фильтр задач"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {FILTERS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        )}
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
      </div>
      <ErrorAlert message={meta.error} onRetry={meta.reload} />
      {view === "list" ? (
        // Новый фильтр — новый список: сбрасывает страницы и черновики.
        <TaskList
          key={`${status}-${kind}`}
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
          <TaskCalendar root={root} base={base} kind={kind} />
        </>
      )}
    </>
  );
}
