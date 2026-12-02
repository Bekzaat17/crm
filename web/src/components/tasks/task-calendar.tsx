"use client";
import { useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, MapPin, Users } from "lucide-react";
import { todayInput } from "@/lib/format";
import type { Task, TaskWeek } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";

const dayTitle = new Intl.DateTimeFormat("ru", {
  weekday: "short",
  day: "numeric",
  month: "short",
});
const clock = new Intl.DateTimeFormat("ru", {
  hour: "2-digit",
  minute: "2-digit",
});

/** Дата ГГГГ-ММ-ДД без сдвига часового пояса. */
function localDate(value: string) {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function shiftWeek(start: string, weeks: number) {
  const day = localDate(start);
  day.setDate(day.getDate() + weeks * 7);
  return day.toLocaleDateString("en-CA");
}

function taskState(task: Task) {
  if (task.completed) return "week-task-done";
  return task.overdue ? "week-task-overdue" : "";
}

function WeekTask({
  task,
  href,
  showKind,
}: {
  task: Task;
  href: string;
  showKind: boolean;
}) {
  return (
    <Link className={`week-task ${taskState(task)}`} href={href}>
      <span className="week-time">
        {clock.format(new Date(task.due_at))}
        {showKind && ` · ${task.kind_label}`}
      </span>
      <strong>{task.client_name}</strong>
      <span>{task.title}</span>
      {task.location && (
        <span className="week-meta">
          <MapPin size={12} aria-hidden /> {task.location}
        </span>
      )}
      {task.team && (
        <span className="week-meta">
          <Users size={12} aria-hidden /> {task.team}
        </span>
      )}
      <span className="week-meta muted">{task.assignee_name}</span>
    </Link>
  );
}

/** Неделя задач по дням: выезды за пациентом, встречи и звонки. */
export function TaskCalendar({
  root,
  base,
  kind,
}: {
  root: string;
  base: string;
  kind: string;
}) {
  // Пусто — текущая неделя по часовому поясу CRM.
  const [start, setStart] = useState("");
  const query = new URLSearchParams({ start, kind });
  const week = useResource<TaskWeek>(`${root}/calendar?${query}`, {
    refreshMs: 60000,
  });
  const data = week.data;
  const today = todayInput();
  const move = (weeks: number) =>
    data && setStart(shiftWeek(data.start, weeks));
  return (
    <>
      <div className="calendar-nav">
        <button
          className="icon-button"
          aria-label="Предыдущая неделя"
          disabled={!data}
          onClick={() => move(-1)}
        >
          <ChevronLeft size={18} />
        </button>
        <button className="button secondary" onClick={() => setStart("")}>
          Эта неделя
        </button>
        <button
          className="icon-button"
          aria-label="Следующая неделя"
          disabled={!data}
          onClick={() => move(1)}
        >
          <ChevronRight size={18} />
        </button>
        {data && (
          <strong>
            {dayTitle.format(localDate(data.days[0].date))} —{" "}
            {dayTitle.format(localDate(data.days[6].date))}
          </strong>
        )}
      </div>
      <ErrorAlert message={week.error} onRetry={week.reload} />
      {!data ? (
        <LoadingState text="Загружаем неделю…" />
      ) : (
        <div className="week-grid">
          {data.days.map((day) => (
            <section
              key={day.date}
              className={`week-day ${day.date === today ? "week-today" : ""}`}
            >
              <h3>{dayTitle.format(localDate(day.date))}</h3>
              {day.items.length ? (
                day.items.map((task) => (
                  <WeekTask
                    key={task.id}
                    task={task}
                    href={`${base}/leads/${task.lead_id}`}
                    showKind={!kind}
                  />
                ))
              ) : (
                <p className="muted small">Свободно</p>
              )}
            </section>
          ))}
        </div>
      )}
      {data?.truncated && (
        <p className="small muted">
          Показаны первые 300 задач недели. Выберите вид задачи, чтобы увидеть
          остальные.
        </p>
      )}
    </>
  );
}
