"use client";
import { useState } from "react";
import { Phone } from "lucide-react";
import { api } from "@/lib/api";
import { fromLocalInput } from "@/lib/format";
import { callerLabel } from "@/lib/lead";
import type { CallOutcome, LeadRecord } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import {
  OutcomeButtons,
  type OutcomeOption,
} from "@/components/ui/outcome-buttons";

const OUTCOMES: OutcomeOption<CallOutcome>[] = [
  { value: "reached", label: "Дозвонились", primary: true },
  { value: "no_answer", label: "Не ответили" },
  { value: "busy", label: "Занято" },
  { value: "wrong_number", label: "Неверный номер" },
];

const telHref = (phone: string) => `tel:${phone.replace(/[^\d+]/g, "")}`;

/** Номера обращения: звонящий родственник и сам клиент. */
export function PhoneLinks({ lead }: { lead: LeadRecord }) {
  const numbers = [
    lead.caller_phone && {
      phone: lead.caller_phone,
      label: callerLabel(lead),
    },
    lead.phone && { phone: lead.phone, label: lead.client_name },
  ].filter(Boolean) as { phone: string; label: string }[];
  if (!numbers.length)
    return <p className="small muted">Телефон не указан в карточке.</p>;
  return (
    <div className="phone-links">
      {numbers.map((n) => (
        <a key={n.phone} className="button secondary" href={telHref(n.phone)}>
          <Phone size={15} aria-hidden />
          <span>
            {n.phone}
            <small>{n.label}</small>
          </span>
        </a>
      ))}
    </div>
  );
}

/** Итог звонка одним нажатием; detailed — с комментарием и временем перезвона. */
export function CallActions({
  root,
  lead,
  detailed = false,
  onLogged,
}: {
  root: string;
  lead: LeadRecord;
  detailed?: boolean;
  onLogged: (lead: LeadRecord) => void;
}) {
  const { busy, error, run } = useMutation();
  const [note, setNote] = useState("");
  const [callback, setCallback] = useState("");
  const log = (outcome: CallOutcome) =>
    run(async () => {
      const saved = await api<LeadRecord>(`${root}/leads/${lead.id}/calls`, {
        outcome,
        note,
        next_contact_at: fromLocalInput(callback),
      });
      setNote("");
      setCallback("");
      onLogged(saved);
    });
  return (
    <div className="call-actions">
      <ErrorAlert message={error} />
      {detailed && (
        <div className="form-grid">
          <label>
            Комментарий к звонку
            <input
              value={note}
              maxLength={1000}
              onChange={(e) => setNote(e.target.value)}
              placeholder="О чём договорились"
            />
          </label>
          <label>
            Перезвонить
            <input
              type="datetime-local"
              value={callback}
              onChange={(e) => setCallback(e.target.value)}
            />
          </label>
        </div>
      )}
      <OutcomeButtons
        label="Итог звонка"
        options={OUTCOMES}
        disabled={busy}
        onPick={(outcome) => void log(outcome)}
      />
    </div>
  );
}
