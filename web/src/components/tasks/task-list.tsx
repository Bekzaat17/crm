"use client";
import { Fragment, useState } from "react";
import Link from "next/link";
import { formatDateTime, formatDay } from "@/lib/format";
import type { LeadRecord, Task, TaskKindInfo } from "@/lib/types";
import { useInterval } from "@/lib/use-interval";
import { usePagedList } from "@/lib/use-paged-list";
import { ErrorAlert, LoadingState, LoadMore } from "@/components/ui/feedback";
import { TaskItem } from "./task-item";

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

/** Список задач по фильтру и обращения, где пора связаться. */
export function TaskList({
  root,
  base,
  status,
  kind,
  kinds,
}: {
  root: string;
  base: string;
  status: string;
  kind: string;
  kinds: TaskKindInfo[];
}) {
  const [editing, setEditing] = useState(false);
  const tasks = usePagedList<Task>(`${root}/tasks`, { status, kind });
  const contacts = usePagedList<LeadRecord>(`${root}/contacts-due`);
  const refresh = () => {
    tasks.reload();
    contacts.reload();
  };
  // Напоминания обновляются раз в минуту, пока не редактируется форма.
  useInterval(
    refresh,
    editing || tasks.page > 1 || contacts.page > 1 ? null : 60000,
  );
  return (
    <>
      <p className="sales-hint muted small">
        Задач: {tasks.total}. Задачи создаются в карточке обращения, напоминания
        приходят и в уведомления, если они включены в настройках.{" "}
        <button className="text-button" onClick={refresh}>
          Обновить
        </button>
      </p>
      <ErrorAlert message={tasks.error || contacts.error} onRetry={refresh} />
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
                            (matches(t, status) && (!kind || t.kind === kind)),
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
  );
}
