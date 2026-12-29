"use client";
import { InquiryContext } from "@/components/sales/lead-tags";
import { ContactPreferences } from "@/components/intake/contact-preferences";
import { useState } from "react";
import { api } from "@/lib/api";
import { fromLocalInput, toLocalInput } from "@/lib/format";
import type { LeadRecord, PipelineMeta } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { LeadProfileFields, profilePayload } from "./lead-profile-fields";

export function LeadForm({
  root,
  lead,
  meta,
  onSaved,
}: {
  root: string;
  lead: LeadRecord;
  meta: PipelineMeta;
  onSaved: () => void;
}) {
  const { busy, error, run } = useMutation();
  const [stageId, setStageId] = useState(lead.stage);
  const stages = meta.stages.some((s) => s.id === lead.stage)
    ? meta.stages
    : [
        {
          id: lead.stage,
          name: `${lead.stage_label} (архив)`,
          kind: lead.stage_kind,
        },
        ...meta.stages,
      ];
  const branchName =
    meta.branches.find((b) => b.id === lead.branch_id)?.name || "В архиве";
  const open = stages.find((s) => s.id === stageId)?.kind === "open";
  const [queue, setQueue] = useState(
    lead.deferred_until
      ? "deferred"
      : lead.waiting_branch_id
        ? "waiting"
        : "open",
  );
  const refused = stages.find((s) => s.id === stageId)?.kind === "refused";
  return (
    <form
      id="lead-fields"
      className="auth-form card sales-section"
      onSubmit={(e) => {
        e.preventDefault();
        const data = fields(e.currentTarget);
        void run(async () => {
          await api<LeadRecord>(`${root}/leads/${lead.id}`, {
            ...profilePayload(data),
            version: lead.version,
            next_contact_at: fromLocalInput(data.next_contact_at),
          });
          onSaved();
        });
      }}
    >
      <ErrorAlert message={error} />
      <h3>Обращение</h3>
      <label>
        Название
        <input
          name="title"
          required
          maxLength={240}
          defaultValue={lead.title}
        />
      </label>
      <div className="form-grid">
        <label>
          Этап
          <select
            name="stage"
            value={stageId}
            onChange={(e) => setStageId(e.target.value)}
          >
            {stages.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {open && queue === "deferred"
            ? "Вернуть в работу"
            : "Следующий контакт"}
          <input
            required={open && queue === "deferred"}
            name="next_contact_at"
            type="datetime-local"
            defaultValue={toLocalInput(lead.next_contact_at)}
          />
        </label>
      </div>
      {open && (
        <div className="form-grid">
          <label>
            Список
            <select
              name="queue"
              value={queue}
              onChange={(e) => setQueue(e.target.value)}
            >
              <option value="open">В работе</option>
              <option value="waiting">Ожидание места</option>
              <option value="deferred">Отложить до даты</option>
            </select>
          </label>
          {queue === "waiting" && (
            <label>
              Где ждут место
              <select
                name="waiting_branch_id"
                defaultValue={lead.waiting_branch_id || lead.branch_id}
                required
              >
                {meta.branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {queue === "deferred" && (
            <p className="small muted">
              Укажите время возврата. Новое сообщение вернёт обращение раньше.
              Сроки задач сохранятся.
            </p>
          )}
        </div>
      )}
      {refused && (
        <label>
          Причина отказа
          <textarea
            name="refusal_reason"
            required
            maxLength={500}
            defaultValue={lead.refusal_reason}
          />
        </label>
      )}
      <InquiryContext lead={lead} />
      <ContactPreferences
        lead={lead}
        hasCaller={!!lead.client_contacts?.length}
      />
      <details className="optional-panel preferences">
        <summary>Ответственный, филиал и профиль</summary>
        <div className="form-grid">
          <label>
            Ответственный
            <select
              name="assignee_id"
              defaultValue={lead.assignee_id}
              disabled={!meta.can_assign}
            >
              {!meta.assignees.some((a) => a.id === lead.assignee_id) && (
                <option value={lead.assignee_id}>
                  {lead.assignee_name} (доступ отключён)
                </option>
              )}
              {meta.assignees.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Филиал
            <input value={branchName} disabled />
          </label>
        </div>
        <LeadProfileFields meta={meta} lead={lead} clientId={lead.client_id} />
      </details>
      {stages.find((s) => s.id === stageId)?.kind === "admitted" && (
        <p className="small muted">
          После сохранения обращение появится в архиве. Передачу в RehubPro
          нужно подтвердить отдельно.
        </p>
      )}
      <button className="button primary" disabled={busy}>
        Сохранить изменения
      </button>
    </form>
  );
}
