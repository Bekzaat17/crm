"use client";
import { useState } from "react";
import type { Choice, LeadRecord, PipelineMeta } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { useCompany } from "@/components/workspace/company-context";

type Profile = Pick<
  LeadRecord,
  | "source"
  | "caller_id"
  | "addiction"
  | "readiness"
  | "urgent"
  | "referrer_id"
  | "referrer_name"
>;

const EMPTY: Profile = {
  source: "",
  caller_id: "",
  addiction: "",
  readiness: "",
  urgent: false,
  referrer_id: "",
  referrer_name: "",
};
const REFERRAL_SOURCE = "Рекомендация выпускника";

/** Выпускник, который порекомендовал центр: из карточек с сопровождением. */
function ReferrerSelect({
  lead,
  clientId,
}: {
  lead: Profile;
  clientId?: string;
}) {
  const { root } = useCompany();
  const graduates = useResource<{ items: { id: string; name: string }[] }>(
    `${root}/graduates`,
  );
  // Клиент не может порекомендовать центр самому себе.
  const items = (graduates.data?.items || []).filter((g) => g.id !== clientId);
  return (
    <label>
      Кто порекомендовал
      <select name="referrer_id" defaultValue={lead.referrer_id}>
        <option value="">Не указано</option>
        {lead.referrer_id && !items.some((g) => g.id === lead.referrer_id) && (
          <option value={lead.referrer_id}>{lead.referrer_name}</option>
        )}
        {items.map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Флажок «Срочно» отсутствует в FormData, когда снят: передаём явно. */
export function profilePayload(data: Record<string, FormDataEntryValue>) {
  return { ...data, urgent: data.urgent === "on" };
}

function ChoiceSelect({
  name,
  label,
  choices,
  value,
}: {
  name: string;
  label: string;
  choices: Choice[];
  value: string;
}) {
  return (
    <label>
      {label}
      <select name={name} defaultValue={value}>
        <option value="">Не указано</option>
        {choices.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Источник, кто обращается, вид зависимости, готовность и срочность. */
export function LeadProfileFields({
  meta,
  lead = EMPTY,
  contacts,
  clientId,
}: {
  meta: PipelineMeta;
  lead?: Profile;
  /** Клиент обращения — исключается из списка рекомендателей. */
  clientId?: string;
  /** Контактные лица клиента; без них поле «Кто обращается» не показывается. */
  contacts?: LeadRecord["client_contacts"];
}) {
  const archivedSource = lead.source && !meta.sources.includes(lead.source);
  const [source, setSource] = useState(lead.source);
  return (
    <>
      <div className="form-grid">
        <label>
          Источник
          <select
            name="source"
            value={source}
            onChange={(e) => setSource(e.target.value)}
          >
            <option value="">Не указан</option>
            {archivedSource && (
              <option value={lead.source}>{lead.source} (архив)</option>
            )}
            {meta.sources.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {contacts && (
          <label>
            Кто обращается
            <select name="caller_id" defaultValue={lead.caller_id}>
              <option value="">Сам клиент</option>
              {contacts.map((contact) => (
                <option key={contact.id} value={contact.id}>
                  {contact.name} — {contact.relationship}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {source === REFERRAL_SOURCE && (
        <ReferrerSelect lead={lead} clientId={clientId} />
      )}
      <div className="form-grid">
        <ChoiceSelect
          name="addiction"
          label="Вид зависимости"
          choices={meta.addictions}
          value={lead.addiction}
        />
        <ChoiceSelect
          name="readiness"
          label="Готовность пациента"
          choices={meta.readiness}
          value={lead.readiness}
        />
      </div>
      <label className="confirmation-check">
        <input type="checkbox" name="urgent" defaultChecked={lead.urgent} />
        Срочно — острое состояние, нужен быстрый ответ
      </label>
    </>
  );
}
