"use client";
import { Fragment, useState } from "react";
import Link from "next/link";
import { formatDateTime, formatDay } from "@/lib/format";
import type { LeadRecord, PipelineMeta, Task } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { useInterval } from "@/lib/use-interval";
import { usePagedList } from "@/lib/use-paged-list";
import { ErrorAlert, LoadingState, LoadMore } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { TaskCalendar } from "./task-calendar";
import { TaskItem } from "./task-item";

const FILTERS = [
  ["open", "Открытые"],
  ["overdue", "Просроченные"],
  ["today", "До конца дня"],
  ["completed", "Выполненные"],
  ["all", "Все задачи"],
];

function matches(task: Task, status: string) {
  if (status === "all") return true;
  if (status === "completed") return task.completed;
  if (task.completed) return false;
  return status === "overdue" ? task.overdue : true;
}

/** Задачи по дням: выезды и звонки удобнее планировать списком на день. */
function groupByDay(tasks: Task[]) {
  const groups: { day: string; tasks: Task[] }[] = [];
  for (const task of tasks) {
    const day = formatDay(task.due_at);
    const last = groups[groups.length - 1];
    if (last?.day === day) last.tasks.push(task);
    else groups.push({ day, tasks: [task] });
  }
  return groups;
}

type View = "list" | "week";

export function TasksPage() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const [view, setView] = useState<View>("list");
  const [status, setStatus] = useState("open");
  const [kind, setKind] = useState("");
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const kinds = meta.data?.task_kinds || [];
  const [editing, setEditing] = useState(false);
  const listed = view === "list";
  const tasks = usePagedList<Task>(listed ? `${root}/tasks` : null, {
    status,
    kind,
  });
  const contacts = usePagedList<LeadRecord>(
    listed ? `${root}/contacts-due` : null,
  );
  const refresh = () => {
    tasks.reload();
    contacts.reload();
  };
  // Напоминания обновляются раз в минуту, пока не редактируется форма.
  useInterval(
    refresh,
    !listed || editing || tasks.page > 1 || contacts.page > 1 ? null : 60000,
  );
  const switchView = (next: View) => {
    setEditing(false);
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
        <div className="segmented" role="group" aria-label="Вид списка">
          {(
            [
              ["list", "Список"],
              ["week", "Неделя"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={view === value}
              onClick={() => switchView(value)}
            >
              {label}
            </button>
          ))}
        </div>
        {listed && (
          <>
            <label className="sr-only" htmlFor="task-status">
              Фильтр задач
            </label>
            <select
              id="task-status"
              value={status}
              onChange={(e) => {
                setEditing(false);
                setStatus(e.target.value);
              }}
            >
              {FILTERS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </>
        )}
        <label className="sr-only" htmlFor="task-kind">
          Вид задачи
        </label>
        <select
          id="task-kind"
          value={kind}
          onChange={(e) => {
            setEditing(false);
            setKind(e.target.value);
          }}
        >
          <option value="">Все виды</option>
          {kinds.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
        {listed && (
          <>
            <span className="small muted">Задач: {tasks.total}</span>
            <button className="text-button" onClick={refresh}>
              Обновить
            </button>
          </>
        )}
      </div>
      <p className="sales-hint muted small">
        {listed
          ? "Задачи создаются в карточке обращения. Напоминания приходят и в уведомления, если они включены в настройках."
          : "Неделя по дням с адресом и составом выезда. Нажмите на задачу, чтобы открыть обращение."}
      </p>
      {!listed && <TaskCalendar root={root} base={base} kind={kind} />}
      {listed && (
        <>
          <ErrorAlert
            message={tasks.error || contacts.error || meta.error}
            onRetry={() => {
              refresh();
              meta.reload();
            }}
          />
          {tasks.loading && !tasks.items.length ? (
            <LoadingState text="Загружаем задачи…" />
          ) : !tasks.items.length ? (
            <div className="card empty-state">
              <h3>Задач по этому фильтру нет</h3>
              <p>Откройте обращение и добавьте следующий шаг.</p>
            </div>
          ) : (
            <div className="task-list">
              {groupByDay(tasks.items).map((group) => (
                <Fragment key={group.day}>
                  <h3 className="task-day">{group.day}</h3>
                  {group.tasks.map((task) => (
                    <TaskItem
                      key={`${task.id}-${task.version}`}
                      task={task}
                      kinds={kinds}
                      root={root}
                      leadHref={`${base}/leads/${task.lead_id}`}
                      onEditing={setEditing}
                      onSaved={(saved) => {
                        // Строка обновляется на месте; если задача больше не
                        // подходит под фильтр (выполнена в «Открытых»), она
                        // убирается из списка.
                        tasks.setItems((items) =>
                          items
                            .map((t) => (t.id === saved.id ? saved : t))
                            .filter(
                              (t) =>
                                t.id !== saved.id ||
                                (matches(t, status) &&
                                  (!kind || t.kind === kind)),
                            ),
                        );
                        contacts.reload();
                      }}
                    />
                  ))}
                </Fragment>
              ))}
            </div>
          )}
          <LoadMore
            visible={tasks.hasMore}
            loading={tasks.loading}
            onClick={tasks.loadMore}
            label="Загрузить ещё задачи"
          />
          <h2 className="sales-section">
            Пора связаться <span className="subtle-pill">{contacts.total}</span>
          </h2>
          <div className="card">
            {contacts.items.length ? (
              contacts.items.map((lead) => (
                <Link
                  className="client-lead"
                  key={lead.id}
                  href={`${base}/leads/${lead.id}`}
                >
                  <strong>
                    {lead.client_name} · {lead.title}
                  </strong>
                  <span>{formatDateTime(lead.next_contact_at)}</span>
                </Link>
              ))
            ) : (
              <p className="muted small">
                Нет обращений с наступившим временем следующего контакта.
              </p>
            )}
          </div>
          <LoadMore
            visible={contacts.hasMore}
            loading={contacts.loading}
            onClick={contacts.loadMore}
            label="Загрузить ещё контакты"
          />
        </>
      )}
    </>
  );
}
