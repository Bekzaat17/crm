"use client";
import { api } from "@/lib/api";
import { formatDateTime, fromLocalInput } from "@/lib/format";
import type { LeadRecord, TaskKindInfo } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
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
  const { busy, error, run } = useMutation(onChanged);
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
      <article className="card sales-section">
        <h3>Новая задача</h3>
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
          <TaskDetailFields kinds={taskKinds} />
          <label>
            Срок
            <input name="due_at" type="datetime-local" required />
          </label>
          <button className="button secondary" disabled={busy}>
            Добавить задачу
          </button>
        </form>
      </article>
      <article className="card sales-section">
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
          {lead.activities?.map((a) => (
            <article key={a.id}>
              <strong>{a.actor}</strong>
              <time>{formatDateTime(a.created_at)}</time>
              <p>{a.text}</p>
            </article>
          ))}
        </div>
      </article>
    </>
  );
}
