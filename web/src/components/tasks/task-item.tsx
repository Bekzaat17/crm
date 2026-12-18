"use client";
import Link from "next/link";
import { api } from "@/lib/api";
import { formatDateTime, fromLocalInput, toLocalInput } from "@/lib/format";
import type { Task, TaskKindInfo } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { TaskDetailFields } from "./task-detail-fields";

export function TaskItem({
  task,
  kinds,
  root,
  leadHref,
  editing,
  locked,
  onEditing,
  onSaved,
}: {
  task: Task;
  kinds: TaskKindInfo[];
  root: string;
  leadHref: string;
  editing: boolean;
  locked: boolean;
  onEditing: (editing: boolean) => void;
  onSaved: (task: Task) => void;
}) {
  const { busy, error, run } = useMutation();
  const update = (data: Record<string, unknown>) =>
    run(async () => {
      const saved = await api<Task>(`${root}/tasks/${task.id}`, {
        ...data,
        version: task.version,
      });
      onEditing(false);
      onSaved(saved);
    });
  return (
    <article className={`card task-item ${task.overdue ? "task-overdue" : ""}`}>
      <div className="section-title">
        <span className="task-kind">{task.kind_label}</span>
        <span className="subtle-pill">
          {task.cancelled
            ? "Отменена"
            : task.completed
              ? "Выполнена"
              : task.overdue
                ? "Просрочена"
                : "Запланирована"}
        </span>
        <span className="small muted">{task.assignee_name}</span>
      </div>
      <strong>{task.title}</strong>
      <p className={task.overdue ? "overdue" : "muted"}>
        {formatDateTime(task.due_at)}
        {task.location && ` · ${task.location}`}
        {task.team && ` · ${task.team}`}
      </p>
      <Link className="text-button task-lead" href={leadHref}>
        {task.client_name} · {task.lead_title}
      </Link>
      <ErrorAlert message={error} />
      {!editing ? (
        <div className="task-actions">
          {task.cancelled ? (
            <button
              type="button"
              className="button secondary"
              disabled={busy || locked}
              onClick={() => void update({ cancelled: false })}
            >
              Восстановить
            </button>
          ) : (
            <>
              <button
                type="button"
                className="button secondary"
                disabled={busy || locked}
                onClick={() => onEditing(true)}
              >
                Изменить
              </button>
              {task.aftercare ? (
                <Link className="button primary" href={`${leadHref}#aftercare`}>
                  {task.completed ? "Итог звонка" : "Сопровождение"}
                </Link>
              ) : (
                <button
                  type="button"
                  className="button primary"
                  disabled={busy || locked}
                  onClick={() => void update({ completed: !task.completed })}
                >
                  {task.completed ? "Вернуть в работу" : "Выполнить"}
                </button>
              )}
              {!task.completed && !task.aftercare && (
                <button
                  type="button"
                  className="text-button"
                  disabled={busy || locked}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Отменить задачу «" +
                          task.title +
                          "»? Вернуть её можно в разделе «Отменённые».",
                      )
                    )
                      void update({ cancelled: true });
                  }}
                >
                  Отменить задачу
                </button>
              )}
            </>
          )}
        </div>
      ) : (
        <form
          className="auth-form"
          onSubmit={(e) => {
            e.preventDefault();
            const data = fields(e.currentTarget);
            void update({ ...data, due_at: fromLocalInput(data.due_at) });
          }}
        >
          <TaskDetailFields kinds={kinds} task={task} />
          <label>
            Срок
            <input
              name="due_at"
              type="datetime-local"
              required
              defaultValue={toLocalInput(task.due_at)}
            />
          </label>
          <div className="task-actions">
            <button className="button secondary" disabled={busy}>
              Сохранить
            </button>
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => onEditing(false)}
            >
              Отмена
            </button>
          </div>
        </form>
      )}
    </article>
  );
}
