"use client";
import { InquiryContext } from "@/components/sales/lead-tags";
import { ContactPreferences } from "./contact-preferences";
import { useEffect, useState } from "react";
import Link from "next/link";
import { formatDateTime } from "@/lib/format";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { LeadRecord, PhoneMatch, PipelineMeta } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { Dialog } from "@/components/ui/dialog";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { profilePayload } from "@/components/sales/lead-profile-fields";
import { useCompany } from "@/components/workspace/company-context";

const RELATIONSHIPS = [
  "Мать",
  "Отец",
  "Жена",
  "Муж",
  "Сын",
  "Дочь",
  "Брат",
  "Сестра",
  "Другой родственник",
  "Друг или знакомый",
];

type Lookup = { matches: PhoneMatch[]; hidden: number };

/** Совпадения по номеру: подсказка, а не автоматическое объединение. */
function usePhoneLookup(root: string, phone: string) {
  const [result, setResult] = useState<Lookup>({ matches: [], hidden: 0 });
  useEffect(() => {
    let active = true;
    setResult({ matches: [], hidden: 0 });
    const timer = setTimeout(() => {
      if (phone.replace(/\D/g, "").length < 6) return;
      api<Lookup>(`${root}/inquiries/lookup?phone=${encodeURIComponent(phone)}`)
        .then((data) => active && setResult(data))
        .catch(() => active && setResult({ matches: [], hidden: 0 }));
    }, 300);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [root, phone]);
  return result;
}

function Matches({
  lookup,
  chosen,
  onChoose,
}: {
  lookup: Lookup;
  chosen: string;
  onChoose: (match: PhoneMatch | null) => void;
}) {
  const { base } = useCompany();
  if (!lookup.matches.length && !lookup.hidden) return null;
  return (
    <div className="phone-matches" role="status">
      <strong>Этот номер уже есть в CRM</strong>
      {lookup.matches.map((m) => (
        <div key={m.client_id} className="phone-match">
          <span>
            <strong>
              {m.client_name} · {m.matched}
            </strong>
            {m.callers?.map((caller, index) => (
              <button
                key={index}
                type="button"
                className="text-button"
                onClick={() => onChoose({ ...m, ...caller })}
              >
                {caller.caller_name} · {caller.relationship || "Сам пациент"}
              </button>
            ))}
            {m.previous && (
              <Link href={`${base}/leads/${m.previous.id}`}>
                Прошлое обращение · {m.previous.stage} ·{" "}
                {formatDateTime(m.previous.created_at)}
              </Link>
            )}
            {m.open_leads.map((lead) => (
              <Link key={lead.id} href={`${base}/leads/${lead.id}`}>
                {lead.title} ({lead.stage})
              </Link>
            ))}
          </span>
          {(!m.callers?.length || chosen === m.client_id) && (
            <button
              type="button"
              className="text-button"
              aria-pressed={chosen === m.client_id}
              onClick={() => onChoose(chosen === m.client_id ? null : m)}
            >
              {chosen === m.client_id ? "Отменить выбор" : "Выбрать клиента"}
            </button>
          )}
        </div>
      ))}
      {lookup.hidden > 0 && (
        <small className="muted">
          Ещё {lookup.hidden} с этим номером ведут другие сотрудники — уточните
          у руководителя.
        </small>
      )}
    </div>
  );
}

/** Заявка по звонку за несколько секунд: номер, кто звонит, кем приходится. */
export function QuickInquiryDialog({
  meta,
  onClose,
  onCreated,
}: {
  meta: PipelineMeta;
  onClose: () => void;
  onCreated: () => void;
}) {
  const { root, base } = useCompany();
  const router = useRouter();
  const { busy, error, run, setError } = useMutation();
  const [phone, setPhone] = useState("");
  const [relationship, setRelationship] = useState("");
  const [caller, setCaller] = useState("");
  const [repeat, setRepeat] = useState(false);
  function choose(match: PhoneMatch | null) {
    setClientId(match?.client_id ?? "");
    setRelationship(match?.relationship ?? "");
    setCaller(match?.caller_name ?? "");
    setRepeat(!!match && (!!match.previous || !!match.open_leads.length));
  }
  const [clientId, setClientId] = useState("");
  const [handedTo, setHandedTo] = useState("");
  const lookup = usePhoneLookup(root, phone);
  if (handedTo)
    return (
      <Dialog title="Заявка принята" onClose={onClose}>
        <p>
          Заявка передана по очереди: <strong>{handedTo}</strong>. Сотрудник
          получит уведомление.
        </p>
        <button className="button primary" onClick={onClose}>
          Готово
        </button>
      </Dialog>
    );
  return (
    <Dialog title="Новая заявка" onClose={() => !busy && onClose()}>
      <ErrorAlert message={error} />
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          const data = profilePayload(fields(e.currentTarget));
          void run(async () => {
            const lead = await api<LeadRecord & { visible: boolean }>(
              `${root}/inquiries`,
              { ...data, client_id: clientId },
            );
            onCreated();
            if (lead.visible) router.push(`${base}/leads/${lead.id}`);
            else setHandedTo(lead.assignee_name);
          });
        }}
      >
        <label>
          Телефон
          <input
            name="phone"
            type="tel"
            required
            maxLength={40}
            value={phone}
            onChange={(e) => {
              setError("");
              setPhone(e.target.value);
              if (clientId) choose(null);
            }}
            placeholder="+7 7__ ___ __ __"
          />
        </label>
        <Matches lookup={lookup} chosen={clientId} onChoose={choose} />
        <div className="form-grid">
          <label>
            Кто звонит
            <input
              name="caller_name"
              value={caller}
              onChange={(e) => setCaller(e.target.value)}
              required
              maxLength={240}
            />
          </label>
          <label>
            Кем приходится
            <select
              name="relationship"
              value={relationship}
              onChange={(e) => setRelationship(e.target.value)}
            >
              <option value="">Сам пациент</option>
              {relationship && !RELATIONSHIPS.includes(relationship) && (
                <option>{relationship}</option>
              )}
              {RELATIONSHIPS.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>
        </div>
        <InquiryContext key={clientId} repeat={repeat} />
        {relationship && !clientId && (
          <label>
            Имя пациента
            <input
              name="patient_name"
              maxLength={240}
              placeholder="Можно уточнить позже"
            />
          </label>
        )}
        <div className="form-grid">
          <label>
            Источник
            <select name="source" defaultValue="">
              <option value="">Не указан</option>
              {meta.sources.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label>
            Ответственный
            <select name="assignee" defaultValue="auto">
              <option value="auto">По правилам компании</option>
              <option value="me">Взять себе</option>
              {meta.can_assign &&
                meta.assignees.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
            </select>
          </label>
        </div>
        {meta.branches.length > 1 && (
          <label>
            Филиал
            <select name="branch_id" required defaultValue="">
              <option disabled value="">
                Выберите филиал
              </option>
              {meta.branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <ContactPreferences
          key={"contact-" + clientId}
          hasCaller={!!relationship}
        />
        <label>
          Что случилось
          <textarea
            name="comment"
            rows={2}
            maxLength={5000}
            placeholder="Коротко: состояние, что уже пробовали"
          />
        </label>
        <label className="confirmation-check">
          <input type="checkbox" name="urgent" />
          Срочно — острое состояние, нужен быстрый ответ
        </label>
        <button className="button primary" disabled={busy}>
          Принять заявку
        </button>
      </form>
    </Dialog>
  );
}
