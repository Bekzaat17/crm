import { useState } from "react";
import type { LeadRecord } from "@/lib/types";

const languages: Record<string, string> = { kk: "Қазақша", ru: "Русский" };
const channels: Record<string, string> = {
  call: "Звонок",
  whatsapp: "WhatsApp",
  telegram: "Telegram",
};

export function contactPhone(lead: LeadRecord) {
  if (lead.contact_target === "none") return "";
  if (lead.contact_target === "patient") return lead.phone;
  if (lead.contact_target === "caller") return lead.caller_phone;
  return lead.caller_id ? lead.caller_phone : lead.phone;
}

export function ContactSummary({ lead }: { lead: LeadRecord }) {
  const recipient =
    lead.contact_target === "none"
      ? "Не связываться"
      : lead.contact_target === "patient"
        ? "Только пациент"
        : lead.contact_target === "caller"
          ? lead.caller_name
            ? `Только ${lead.caller_name}`
            : "Контакт удалён. Уточните адресата"
          : "Уточните, с кем можно связаться";
  return (
    <p className="contact-summary">
      {[
        recipient,
        languages[lead.language],
        channels[lead.preferred_channel],
        lead.contact_hours,
      ]
        .filter(Boolean)
        .join(" · ")}
    </p>
  );
}

export function ContactPreferences({
  lead,
  hasCaller,
}: {
  lead?: LeadRecord;
  hasCaller: boolean;
}) {
  const [target, setTarget] = useState<string>(lead?.contact_target || "");
  return (
    <details className="optional-panel preferences">
      <summary>
        Условия связи{lead?.language ? ` · ${languages[lead.language]}` : ""}
      </summary>
      <div className="form-grid">
        {lead && !!lead.client_contacts?.length && (
          <label>
            Кто обращается
            <select
              name="caller_id"
              defaultValue={lead.caller_id}
              onChange={() => {
                if (target === "caller") setTarget("none");
              }}
            >
              <option value="">Сам клиент</option>
              {lead.client_contacts.map((contact) => (
                <option key={contact.id} value={contact.id}>
                  {contact.name} — {contact.relationship}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          С кем можно связываться
          <select
            name="contact_target"
            value={!hasCaller && !lead && target === "caller" ? "" : target}
            onChange={(e) => setTarget(e.target.value)}
          >
            <option value="">Уточнить</option>
            <option value="patient">Только с пациентом</option>
            {(hasCaller || lead?.contact_target === "caller") && (
              <option value="caller">Только с тем, кто обратился</option>
            )}
            <option value="none">Не связываться</option>
          </select>
        </label>
        <label>
          Язык общения
          <select name="language" defaultValue={lead?.language || ""}>
            <option value="">Уточнить</option>
            {Object.entries(languages).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Предпочтительный канал
          <select
            name="preferred_channel"
            defaultValue={lead?.preferred_channel || ""}
          >
            <option value="">Уточнить</option>
            {Object.entries(channels).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Удобное время по Казахстану
          <input
            name="contact_hours"
            defaultValue={lead?.contact_hours || ""}
            placeholder="Например, будни с 18 до 20"
            maxLength={80}
          />
        </label>
      </div>
      <p className="small muted">
        Условия действуют для этого обращения. При выборе конкретного человека
        для ответа в чате нужен номер WhatsApp, совпадающий с номером адресата.
      </p>
    </details>
  );
}
