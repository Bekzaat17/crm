"use client";
import { LeadTags } from "@/components/sales/lead-tags";
import { api } from "@/lib/api";
import { useMutation } from "@/lib/use-mutation";
import { useRouter, useSearchParams } from "next/navigation";
import { updateFilters } from "@/lib/use-url-query";
import { useState } from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { formatElapsed } from "@/lib/format";
import { callerLabel } from "@/lib/lead";
import type { LeadRecord, PipelineMeta } from "@/lib/types";
import { useInterval } from "@/lib/use-interval";
import { PageControls, usePageNumber } from "@/components/ui/page-controls";
import type { Page } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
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
  onLogged: (saved: LeadRecord) => void;
}) {
  const router = useRouter();
  const { base } = useCompany();
  const { busy, error, run } = useMutation();
  const who = callerLabel(lead);
  return (
    <article className={`card inbox-item ${lead.urgent ? "inbox-urgent" : ""}`}>
      <header>
        <LeadTags lead={lead} />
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
      {lead.stage_kind !== "open" && (
        <div>
          <strong>Повторное обращение · {lead.stage_label}</strong>
          {lead.repeat_chats?.map((chat) => (
            <button
              key={chat.id}
              className="button secondary"
              disabled={busy}
              onClick={() => {
                if (
                  confirm(
                    "Создать новое обращение и перенести в него этот чат со всей перепиской? Предыдущий результат останется в архиве.",
                  )
                )
                  void run(async () => {
                    const saved = await api<{ id: string }>(
                      `${root}/inbox/${lead.id}/repeat`,
                      { version: lead.version, chat_id: chat.id },
                    );
                    router.push(`${base}/leads/${saved.id}`);
                  });
              }}
            >
              Новое обращение · {chat.label}
            </button>
          ))}
          <ErrorAlert message={error} />
        </div>
      )}
      <PhoneLinks lead={lead} />
      <CallActions root={root} lead={lead} onLogged={onLogged} />
    </article>
  );
}

export function InboxPage() {
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const [creating, setCreating] = useState(false);
  const mine = useSearchParams().get("mine") === "1";
  const page = usePageNumber();
  const inbox = useResource<Page<LeadRecord>>(
    `${root}/inbox?mine=${mine ? "1" : ""}&page=${page}`,
  );
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  // Новые заявки с сайта появляются без перезагрузки страницы.
  useInterval(inbox.reload, creating || page > 1 ? null : 30000);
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
      <ErrorAlert
        message={inbox.error || meta.error}
        onRetry={() => {
          inbox.reload();
          meta.reload();
        }}
      />
      {inbox.error ? null : !inbox.data ? (
        <LoadingState text="Загружаем заявки…" />
      ) : !inbox.data.items.length ? (
        <div className="card empty-state">
          <h3>
            {page > 1
              ? "На этой странице больше нет заявок"
              : "Все заявки разобраны"}
          </h3>
          <p>
            Здесь новые заявки и клиенты, которым не ответили в мессенджере.
            Если клиент написал, ответьте в чате или отметьте успешный звонок.
          </p>
        </div>
      ) : (
        <div className="inbox-list">
          {inbox.data.items.map((lead) => (
            <InboxItem
              key={lead.id}
              lead={lead}
              root={root}
              href={`${base}/leads/${lead.id}`}
              onLogged={inbox.reload}
            />
          ))}
        </div>
      )}
      {inbox.data && (
        <PageControls
          page={page}
          total={inbox.data.total}
          more={inbox.data.has_more}
        />
      )}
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
