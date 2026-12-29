"use client";
import { InquiryContext } from "@/components/sales/lead-tags";
import { ContactPreferences } from "@/components/intake/contact-preferences";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, errorMessage } from "@/lib/api";
import type { ClientRecord, LeadRecord, Page, PipelineMeta } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { useMutation } from "@/lib/use-mutation";
import { Dialog } from "@/components/ui/dialog";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { useCompany } from "@/components/workspace/company-context";
import { LeadProfileFields, profilePayload } from "./lead-profile-fields";

type Suggestion = Pick<
  ClientRecord,
  "id" | "name" | "phone" | "leads_total" | "contacts"
>;

export function NewLeadDialog({
  meta,
  client,
  onClose,
}: {
  meta: PipelineMeta;
  client?: Suggestion;
  onClose: () => void;
}) {
  const { root, base } = useCompany();
  const router = useRouter();
  const { busy, error, setError, run } = useMutation();
  const [search, setSearch] = useState(client?.name || "");
  const [chosen, setChosen] = useState<Suggestion | null>(client || null);
  const [callerId, setCallerId] = useState("");
  const details = useResource<ClientRecord>(
    chosen && chosen.id !== client?.id ? `${root}/clients/${chosen.id}` : null,
  );
  const selected = chosen?.id === client?.id ? client : details.data;
  const [suggestions, setSuggestions] = useState<Suggestion[]>(
    client ? [client] : [],
  );
  useEffect(() => {
    if (client && search === client.name) return;
    let active = true;
    const timer = setTimeout(() => {
      api<Page<ClientRecord>>(`${root}/clients?q=${encodeURIComponent(search)}`)
        .then((result) => active && setSuggestions(result.items))
        .catch((cause) => active && setError(errorMessage(cause)));
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [root, search, client, setError]);
  return (
    <Dialog title="Новое обращение" onClose={() => !busy && onClose()}>
      <ErrorAlert message={error} />
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          const data = fields(e.currentTarget);
          void run(async () => {
            const lead = await api<LeadRecord>(
              `${root}/leads`,
              profilePayload(data),
            );
            router.push(`${base}/leads/${lead.id}`);
          });
        }}
      >
        <label>
          Найти клиента
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Имя или телефон"
          />
        </label>
        <label>
          Клиент
          <select
            name="client_id"
            required
            value={chosen?.id || ""}
            onChange={(e) => {
              setCallerId("");
              setChosen(
                suggestions.find((c) => c.id === e.target.value) || null,
              );
            }}
          >
            <option value="">Выберите клиента</option>
            {/* Выбранный клиент остаётся в списке, даже если поиск его не нашёл. */}
            {chosen && !suggestions.some((c) => c.id === chosen.id) && (
              <option value={chosen.id}>
                {chosen.name} {chosen.phone}
              </option>
            )}
            {suggestions.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} {c.phone}
              </option>
            ))}
          </select>
        </label>
        <p className="small muted">
          Если клиента ещё нет, сначала создайте карточку в разделе «Клиенты».
        </p>
        <label>
          Название обращения
          <input
            name="title"
            required
            maxLength={240}
            placeholder="Например, первичная консультация"
          />
        </label>
        {details.error && (
          <ErrorAlert message={details.error} onRetry={details.reload} />
        )}
        {details.loading && <p>Загружаем историю клиента…</p>}
        {selected && (
          <InquiryContext key={selected.id} repeat={!!selected.leads_total} />
        )}
        {!!selected?.contacts?.length && (
          <label>
            Кто обращается
            <select
              name="caller_id"
              value={callerId}
              onChange={(e) => setCallerId(e.target.value)}
            >
              <option value="">Сам пациент</option>
              {selected.contacts.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} · {c.relationship}
                </option>
              ))}
            </select>
          </label>
        )}
        <ContactPreferences hasCaller={!!callerId} key={chosen?.id} />
        <LeadProfileFields meta={meta} clientId={chosen?.id} />
        <div className="form-grid">
          <label>
            Ответственный
            <select name="assignee_id" required>
              {meta.assignees.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Филиал
            <select name="branch_id" required disabled={!meta.branches.length}>
              {meta.branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!meta.branches.length && (
          <p className="small muted">
            Нет действующих филиалов. Владелец или администратор может
            восстановить филиал в настройках.
          </p>
        )}
        <button
          className="button primary"
          disabled={busy || !selected || !meta.branches.length}
        >
          Создать обращение
        </button>
      </form>
    </Dialog>
  );
}
