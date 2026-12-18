"use client";

import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { ClientRecord, LeadRecord } from "@/lib/types";
import { useInterval } from "@/lib/use-interval";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert } from "@/components/ui/feedback";
import { AdmissionForm, type Center, type Draft } from "./admission-form";

type Transfer = {
  id: string;
  can_replace: boolean;
  center_id: string;
  center_name: string;
  domain: string;
  status: string;
  status_label: string;
  profile_version: number;
  attempt_count: number;
  resident_id: string;
  last_error: string;
  next_attempt_at: string | null;
  attempts: {
    number: number;
    outcome: string;
    http_status: number | null;
    started_at: string;
  }[];
};
const errorLabels: Record<string, string> = {
  stage_changed: "Этап изменился. Дальнейшие отправки остановлены.",
  catalog_changed:
    "Справочник зависимостей изменился. Обновите подключение центра и подтвердите исправленные данные.",
  network_error: "Сеть недоступна; CRM повторит передачу.",
  connection_inactive: "Центр отключён или не проверен.",
  remote_access_denied:
    "Центр не разрешил доступ. Проверьте ключ, лицензию и сетевые настройки.",
  remote_conflict: "Центр сообщил о конфликте данных. Нужна ручная проверка.",
  invalid_response: "Центр вернул неподтверждённый ответ.",
  connection_configuration: "Проверьте настройки ключа подключения.",
  unsafe_destination: "Адрес центра не прошёл проверку безопасности.",
  redirect_forbidden: "Центр перенаправляет запрос. Проверьте адрес API.",
};
export function Admission({
  root,
  lead,
  canSend,
  onSaved,
}: {
  root: string;
  lead: LeadRecord;
  canSend: boolean;
  onSaved: () => void;
}) {
  const allowed = canSend && lead.stage_kind === "admitted";
  const draft = useResource<Draft>(
    allowed
      ? `${root}/leads/${lead.id}/admission-draft?v=${lead.version}`
      : null,
  );
  // Центры и карточка клиента не меняются во время опроса — грузим один раз.
  const destinations = useResource<{ items: Center[] }>(
    allowed ? `${root}/destinations` : null,
  );
  const card = useResource<ClientRecord>(
    allowed ? `${root}/clients/${lead.client_id}` : null,
  );
  const history = useResource<{ items: Transfer[] }>(
    `${root}/leads/${lead.id}/transfers`,
  );
  const centers = destinations.data?.items || [];
  const client = card.data;
  const transfers = history.data?.items || [];
  const replacement = transfers.find((t) => t.can_replace);
  const showForm = !transfers.length || Boolean(replacement && allowed);
  const error =
    draft.error || destinations.error || card.error || history.error;
  const {
    busy,
    error: mutationError,
    run,
  } = useMutation(() => {
    history.reload();
    card.reload();
    draft.reload();
    onSaved();
  });
  const inFlight = transfers.some((t) =>
    ["pending", "retry", "sending"].includes(t.status),
  );
  // Пока передача в очереди, каждые 5 секунд обновляется только её статус.
  useInterval(history.reload, inFlight ? 5000 : null);
  return (
    <section className="admission-section">
      {showForm && allowed && (
        <p className="card-intro">
          Создание резидента выполняется только после вашего подтверждения
          фактического поступления. Повторные попытки используют одну и ту же
          операцию.
        </p>
      )}
      <ErrorAlert message={error || mutationError} />
      {transfers.map((transfer) => (
        <article className="transfer-card" key={transfer.id}>
          <div className="section-title">
            <strong>{transfer.center_name}</strong>
            <span className="subtle-pill">{transfer.status_label}</span>
          </div>
          <p>
            {transfer.domain} · Попыток: {transfer.attempt_count}
            {transfer.resident_id ? ` · Резидент №${transfer.resident_id}` : ""}
          </p>
          {transfer.status === "delivered" &&
            transfer.profile_version === 2 && (
              <p>Центр подтвердил создание резидента и карточки СОЗА.</p>
            )}
          {transfer.last_error && (
            <p className="transfer-error">
              {errorLabels[transfer.last_error] ||
                "Передача требует внимания. Проверьте подключение центра."}
            </p>
          )}
          {transfer.next_attempt_at && (
            <p>Следующая попытка: {formatDateTime(transfer.next_attempt_at)}</p>
          )}
          <details>
            <summary>История доставки</summary>
            {transfer.attempts.map((attempt) => (
              <p key={attempt.number}>
                Попытка {attempt.number} · {formatDateTime(attempt.started_at)}{" "}
                ·{" "}
                {attempt.http_status
                  ? `HTTP ${attempt.http_status}`
                  : "Без HTTP-ответа"}{" "}
                ·{" "}
                {attempt.outcome === "delivered"
                  ? "Подтверждена"
                  : attempt.outcome === "unknown"
                    ? "Результат пока неизвестен"
                    : "Не подтверждена"}
              </p>
            ))}
          </details>
          {allowed &&
            !transfer.can_replace &&
            ["failed", "blocked", "conflict"].includes(transfer.status) && (
              <button
                className="button secondary"
                disabled={busy}
                onClick={() =>
                  run(() => api(`${root}/transfers/${transfer.id}/retry`, {}))
                }
              >
                Повторить исходную передачу
              </button>
            )}
        </article>
      ))}
      {showForm && !history.loading && !error && (
        <>
          {lead.stage_kind !== "admitted" ? (
            <p>После выбора этапа «Поступил» откроется подготовка карточек.</p>
          ) : !canSend ? (
            <p>
              Поступление отмечено. Подтвердить передачу может сотрудник с
              правом отправки в центр.
            </p>
          ) : destinations.loading || !client || !draft.data ? (
            <p>Готовим карточки…</p>
          ) : (
            <AdmissionForm
              lead={lead}
              client={client}
              centers={
                replacement?.status === "conflict"
                  ? centers.filter((c) => c.id === replacement.center_id)
                  : centers
              }
              draft={draft.data}
              busy={busy}
              submit={(data) =>
                void run(async () => {
                  await api(`${root}/leads/${lead.id}/transfers`, {
                    ...data,
                    replace_id: replacement?.id,
                  });
                })
              }
            />
          )}
        </>
      )}
    </section>
  );
}
