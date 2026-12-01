"use client";
import type { Choice, LeadRecord, PipelineMeta } from "@/lib/types";

type Profile = Pick<
  LeadRecord,
  "source" | "caller_id" | "addiction" | "readiness" | "urgent"
>;

const EMPTY: Profile = {
  source: "",
  caller_id: "",
  addiction: "",
  readiness: "",
  urgent: false,
};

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
}: {
  meta: PipelineMeta;
  lead?: Profile;
  /** Контактные лица клиента; без них поле «Кто обращается» не показывается. */
  contacts?: LeadRecord["client_contacts"];
}) {
  const archivedSource = lead.source && !meta.sources.includes(lead.source);
  return (
    <>
      <div className="form-grid">
        <label>
          Источник
          <select name="source" defaultValue={lead.source}>
            <option value="">Не указан</option>
            {archivedSource && (
              <option value={lead.source}>{lead.source} (архив)</option>
            )}
            {meta.sources.map((source) => (
              <option key={source} value={source}>
                {source}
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
