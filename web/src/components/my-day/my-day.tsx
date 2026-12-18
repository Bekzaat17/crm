"use client";
import Link from "next/link";
import { NewInquiry } from "./new-inquiry";
import {
  ArrowRight,
  CalendarClock,
  Clock3,
  MessageCircleWarning,
  PhoneCall,
} from "lucide-react";
import { formatElapsed, formatShort } from "@/lib/format";
import { callerLabel } from "@/lib/lead";
import type { LeadRecord, MyDay, MyDaySection, Task } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";

function Block<T>({
  title,
  icon: Icon,
  section,
  empty,
  more,
  render,
}: {
  title: string;
  icon: typeof Clock3;
  section: MyDaySection<T>;
  empty: string;
  more: string;
  render: (item: T) => React.ReactNode;
}) {
  return (
    <article className="card my-day-block">
      <div className="section-title">
        <h2 className="icon-heading">
          <Icon size={17} aria-hidden /> {title}
          <span className="subtle-pill">{section.count}</span>
        </h2>
      </div>
      {section.items.length ? (
        <ul className="my-day-list">{section.items.map(render)}</ul>
      ) : (
        <p className="small muted">{empty}</p>
      )}
      {section.count > section.items.length && (
        <Link className="text-button" href={more}>
          Показать все <ArrowRight size={14} />
        </Link>
      )}
    </article>
  );
}

/** «Мой день»: кому ответить, что просрочено и что сделать сегодня. */
export function MyDayPage() {
  const { root, base, session, organization } = useCompany();
  const { data, error, reload } = useResource<MyDay>(`${root}/my-day`, {
    refreshMs: 60000,
  });
  const first = session.user?.name.split(" ")[0];
  const leadLink = (lead: LeadRecord, extra: string) => (
    <li key={lead.id}>
      <Link href={`${base}/leads/${lead.id}`}>
        <strong>{callerLabel(lead)}</strong>
        <span className="small muted">
          {lead.title} · {extra}
        </span>
      </Link>
    </li>
  );
  const taskLink = (task: Task) => (
    <li key={task.id}>
      <Link
        href={`${base}/leads/${task.lead_id}${task.aftercare ? "#aftercare" : ""}`}
      >
        <strong>
          {task.kind_label}: {task.title}
        </strong>
        <span className={`small ${task.overdue ? "overdue" : "muted"}`}>
          {task.client_name} · {formatShort(task.due_at)}
          {task.location && ` · ${task.location}`}
        </span>
      </Link>
    </li>
  );
  return (
    <>
      <PageHeading
        eyebrow={organization.name}
        title={`Здравствуйте${first ? `, ${first}` : ""}`}
        description="Что сделать сегодня по вашим обращениям."
        actions={<NewInquiry refresh={reload} />}
      />
      <ErrorAlert message={error} onRetry={reload} />
      {!data ? (
        <LoadingState />
      ) : (
        <>
          {data.team && (
            <div className="reminder-banner" role="status">
              <div>
                <strong>По команде</strong>
                <p>
                  Без ответа: {data.team.waiting}. Просроченные задачи:{" "}
                  {data.team.overdue}.
                </p>
              </div>
              <Link className="button secondary" href={`${base}/inbox`}>
                Открыть «Входящие»
              </Link>
            </div>
          )}
          <div className="my-day-grid">
            <Block
              title="Ответить"
              icon={MessageCircleWarning}
              section={data.waiting}
              empty="Всем ответили."
              more={`${base}/inbox?mine=1`}
              render={(lead) =>
                leadLink(
                  lead,
                  `ждёт ${formatElapsed(lead.awaiting_reply_since || lead.created_at)}`,
                )
              }
            />
            <Block
              title="Просрочено"
              icon={Clock3}
              section={data.overdue}
              empty="Просроченных задач нет."
              more={`${base}/tasks?mine=1&status=overdue`}
              render={taskLink}
            />
            <Block
              title="Сегодня"
              icon={CalendarClock}
              section={data.today}
              empty="На сегодня задач больше нет."
              more={`${base}/tasks?mine=1&status=today`}
              render={taskLink}
            />
            <Block
              title="Связаться сегодня"
              icon={PhoneCall}
              section={data.contacts}
              empty="Запланированных контактов на сегодня нет."
              more={`${base}/tasks?mine=1&status=contacts`}
              render={(lead) =>
                leadLink(lead, formatShort(lead.next_contact_at))
              }
            />
          </div>
        </>
      )}
    </>
  );
}
