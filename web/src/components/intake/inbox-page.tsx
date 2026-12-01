"use client";
import { useState } from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { formatElapsed } from "@/lib/format";
import type { LeadRecord, PipelineMeta } from "@/lib/types";
import { useInterval } from "@/lib/use-interval";
import { usePagedList } from "@/lib/use-paged-list";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState, LoadMore } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { CallActions, PhoneLinks } from "./call-actions";
import { QuickInquiryDialog } from "./quick-inquiry-dialog";

function InboxItem({
  lead,
  root,
  href,
  onLogged,
}: {
  lead: LeadRecord;
  root: string;
  href: string;
  onLogged: () => void;
}) {
  const who = lead.caller_name
    ? `${lead.caller_relationship}: ${lead.caller_name}`
    : lead.client_name;
  return (
    <article className={`card inbox-item ${lead.urgent ? "inbox-urgent" : ""}`}>
      <header>
        {lead.urgent && <span className="urgent-pill">Срочно</span>}
        <span className="inbox-wait">
          {lead.awaiting_reply_since
            ? `Ждёт ответа в мессенджере ${formatElapsed(lead.awaiting_reply_since)}`
            : `Ждёт ${formatElapsed(lead.created_at)}`}
        </span>
        <span className="small muted">
          {lead.source || "Источник не указан"} · {lead.assignee_name}
        </span>
      </header>
      <Link className="inbox-title" href={href}>
        <strong>{who}</strong>
        <span>{lead.title}</span>
      </Link>
      <PhoneLinks lead={lead} />
      <CallActions root={root} lead={lead} onLogged={onLogged} />
    </article>
  );
}

export function InboxPage() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const [creating, setCreating] = useState(false);
  const inbox = usePagedList<LeadRecord>(`${root}/inbox`);
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  // Новые заявки с сайта появляются без перезагрузки страницы.
  useInterval(inbox.reload, creating || inbox.page > 1 ? null : 30000);
  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Входящие"}
        description={item?.description}
        actions={
          <button
            className="button primary"
            disabled={!meta.data}
            onClick={() => setCreating(true)}
          >
            <Plus size={16} /> Новая заявка
          </button>
        }
      />
      <ErrorAlert
        message={inbox.error || meta.error}
        onRetry={() => {
          inbox.reload();
          meta.reload();
        }}
      />
      {inbox.loading && !inbox.items.length ? (
        <LoadingState text="Загружаем заявки…" />
      ) : !inbox.items.length ? (
        <div className="card empty-state">
          <h3>Все заявки разобраны</h3>
          <p>
            Здесь новые заявки и клиенты, которым не ответили в мессенджере.
            Заявка уходит, когда отмечен итог звонка, отправлен ответ или сменён
            этап.
          </p>
        </div>
      ) : (
        <div className="inbox-list">
          {inbox.items.map((lead) => (
            <InboxItem
              key={lead.id}
              lead={lead}
              root={root}
              href={`${base}/leads/${lead.id}`}
              onLogged={() =>
                inbox.setItems((items) => items.filter((l) => l.id !== lead.id))
              }
            />
          ))}
        </div>
      )}
      <LoadMore
        visible={inbox.hasMore}
        loading={inbox.loading}
        onClick={inbox.loadMore}
        label="Загрузить ещё заявки"
      />
      {creating && meta.data && (
        <QuickInquiryDialog
          meta={meta.data}
          onClose={() => setCreating(false)}
          onCreated={inbox.reload}
        />
      )}
    </>
  );
}
