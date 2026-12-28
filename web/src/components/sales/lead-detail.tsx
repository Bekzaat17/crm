"use client";
import Link from "next/link";
import { formatDateTime } from "@/lib/format";
import { useParams } from "next/navigation";
import { ArrowLeft, ArrowRight } from "lucide-react";
import type { LeadRecord, PipelineMeta } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { Admission } from "@/components/integrations/admission";
import { useCompany } from "@/components/workspace/company-context";
import { CallActions, PhoneLinks } from "@/components/intake/call-actions";
import { LeadAssistant } from "@/components/assistant/lead-assistant";
import { LeadAftercare } from "@/components/aftercare/lead-aftercare";
import { LeadActivity } from "./lead-activity";
import { LeadScenarioRuns } from "./lead-scenario-runs";
import { LeadConversations } from "./lead-conversations";
import { LeadForm } from "./lead-form";

export function LeadDetail() {
  const { leadId } = useParams<{ leadId: string }>();
  const { root, base, organization } = useCompany();
  const lead = useResource<LeadRecord>(`${root}/leads/${leadId}`);
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  if (lead.error || meta.error)
    return (
      <ErrorAlert
        message={lead.error || meta.error}
        onRetry={() => {
          if (lead.error) lead.reload();
          if (meta.error) meta.reload();
        }}
      />
    );
  if (!lead.data || !meta.data) return <LoadingState />;
  const record = lead.data;
  const closed = record.stage_kind !== "open";
  const scope = closed
    ? "archive"
    : record.deferred_until
      ? "deferred"
      : record.waiting_branch_id
        ? "waiting"
        : "";
  const note = closed
    ? ""
    : record.deferred_until
      ? ` · Возврат ${formatDateTime(record.deferred_until)}`
      : record.waiting_branch_id
        ? ` · Ожидание места · ${record.waiting_branch_name}`
        : "";
  return (
    <>
      <PageHeading
        eyebrow={organization.name}
        title={record.title}
        description={`${record.stage_label} · ${record.assignee_name}${note}`}
        actions={
          <Link
            className="button secondary"
            href={`${base}/leads${scope ? "?scope=" + scope : ""}`}
          >
            <ArrowLeft size={16} />{" "}
            {closed ? "К архиву" : scope ? "К списку" : "К воронке"}
          </Link>
        }
      />
      <nav className="lead-shortcuts" aria-label="В карточке обращения">
        <Link
          className="text-button"
          href={`${base}/clients/${record.client_id}`}
        >
          Карточка клиента: {record.client_name} <ArrowRight size={14} />
        </Link>
        <a href="#lead-fields">Этап и данные</a>
        <a href="#lead-tasks">Задачи · {record.task_count ?? 0}</a>
        <a href="#lead-history">История</a>
        {record.stage_kind === "admitted" && (
          <a href="#aftercare">Сопровождение</a>
        )}
      </nav>
      <details
        id="admission"
        key={record.id + "-" + record.version}
        className="card sales-section optional-panel"
        open={record.stage_kind === "admitted"}
      >
        <summary>Поступление · резидент и СОЗА</summary>
        <Admission
          root={root}
          lead={record}
          canSend={meta.data.can_send}
          onSaved={lead.reload}
        />
      </details>
      <article className="card sales-section">
        <h3>Звонок</h3>
        <PhoneLinks lead={record} />
        <CallActions
          root={root}
          lead={record}
          detailed
          onLogged={lead.reload}
        />
      </article>
      <LeadAssistant lead={record} meta={meta.data} onChanged={lead.reload} />
      <LeadForm
        key={record.version}
        root={root}
        lead={record}
        meta={meta.data}
        onSaved={() => {
          lead.reload();
          window.scrollTo(0, 0);
        }}
      />
      <LeadAftercare lead={record} onChanged={lead.reload} />
      <LeadConversations
        root={root}
        path={`${root}/leads/${record.id}/conversations?v=${record.version}`}
        onReplied={lead.reload}
      />
      <LeadScenarioRuns
        path={`${root}/leads/${record.id}/scenario-runs`}
        revision={record.version}
      />
      <LeadActivity
        root={root}
        lead={record}
        taskKinds={meta.data.task_kinds}
        onChanged={lead.reload}
      />
    </>
  );
}
