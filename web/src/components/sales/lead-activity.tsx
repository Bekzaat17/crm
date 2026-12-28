"use client";
import { useState } from "react";
import { PageControls } from "@/components/ui/page-controls";
import { useResource } from "@/lib/use-resource";
import { api } from "@/lib/api";
import { formatDateTime, fromLocalInput } from "@/lib/format";
import type { LeadRecord, TaskKindInfo } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { TaskItem } from "@/components/tasks/task-item";
import { useCompany } from "@/components/workspace/company-context";
import { TaskDetailFields } from "@/components/tasks/task-detail-fields";

/** Новая задача, комментарий и история обращения. */
export function LeadActivity({
  root,
  lead,
  taskKinds,
  onChanged,
}: {
  root: string;
  lead: LeadRecord;
  taskKinds: TaskKindInfo[];
  onChanged: () => void;
}) {
  const { base } = useCompany();
  const [editing, setEditing] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const history = useResource<LeadRecord>(
    page > 1 ? `${root}/leads/${lead.id}?page=${page}` : null,
  );
  const entry = page === 1 ? lead : history.data;
  const { busy, error, run } = useMutation(() => {
    setPage(1);
    onChanged();
  });
  const submit =
    (
      path: string,
      transform: (data: Record<string, unknown>) => Record<string, unknown>,
    ) =>
    (event: React.FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = fields(form);
      void run(async () => {
        await api(`${root}/leads/${lead.id}/${path}`, transform(data));
        form.reset();
      });
    };
  return (
    <>
      <ErrorAlert message={error} />
      <div id="lead-tasks">
        {!!lead.tasks?.length && (
          <details className="card sales-section optional-panel">
            <summary>Открытые задачи · {lead.task_count}</summary>
            {lead.tasks.map((t) => (
              <TaskItem
                key={t.id + "-" + t.version}
                task={t}
                root={root}
                kinds={taskKinds}
                leadHref={base + "/leads/" + lead.id}
                editing={editing === t.id}
                locked={!!editing && editing !== t.id}
                onEditing={(v) => setEditing(v ? t.id : null)}
                onSaved={() => {
                  setEditing(null);
                  onChanged();
                }}
              />
            ))}
            {(lead.task_count || 0) > 5 && (
              <p>
                Здесь показаны 5 ближайших задач. Все задачи доступны в разделе
                «Задачи».
              </p>
            )}
          </details>
        )}
        <details className="card sales-section optional-panel">
          <summary>Добавить задачу</summary>
          <p className="card-intro">
            Ответственный — {lead.assignee_name}. Все задачи доступны в разделе
            «Задачи».
          </p>
          <form
            className="auth-form"
            onSubmit={submit("tasks", (data) => ({
              ...data,
              due_at: fromLocalInput(data.due_at as string),
            }))}
          >
            <TaskDetailFields
              key={lead.contact_target}
              kinds={taskKinds.filter(
                (k) => k.value !== "call" || lead.contact_target !== "none",
              )}
            />
            <label>
              Срок
              <input name="due_at" type="datetime-local" required />
            </label>
            <button className="button secondary" disabled={busy}>
              Добавить задачу
            </button>
          </form>
        </details>
      </div>
      <article id="lead-history" className="card sales-section">
        <h3>История и комментарии</h3>
        <form className="auth-form" onSubmit={submit("comments", (d) => d)}>
          <label>
            Комментарий
            <textarea name="text" required maxLength={5000} rows={3} />
          </label>
          <button className="button secondary" disabled={busy}>
            Добавить комментарий
          </button>
        </form>
        <div className="sales-history">
          <ErrorAlert message={history.error} onRetry={history.reload} />
          {page > 1 && history.loading ? (
            <p>Загружаем историю…</p>
          ) : (
            entry?.activities?.map((a) => (
              <article key={a.id}>
                <strong>{a.actor}</strong>
                <time>{formatDateTime(a.created_at)}</time>
                <p>{a.text}</p>
              </article>
            ))
          )}
        </div>
        <PageControls
          page={page}
          onPage={setPage}
          total={lead.activities_total || 0}
          more={!!entry?.activities_more}
        />
      </article>
    </>
  );
}
