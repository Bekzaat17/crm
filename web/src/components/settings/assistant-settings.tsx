"use client";
import { api } from "@/lib/api";
import type { AssistantInfo } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { useCompany } from "@/components/workspace/company-context";

/** Включение ИИ-помощника и согласие на внешнего провайдера. */
export function AssistantSettings() {
  const { root } = useCompany();
  const info = useResource<AssistantInfo>(`${root}/assistant`);
  const save = useMutation(info.reload);
  const data = info.data;
  const toggle = (flag: "enabled" | "allow_external", value: boolean) =>
    void save.run(() =>
      api(`${root}/assistant`, { [flag]: value, version: data?.version }),
    );
  return (
    <article className="card">
      <div className="section-title">
        <h2>ИИ-помощник</h2>
      </div>
      <p className="card-intro">
        Помощник разбирает историю обращения, переписку и записи звонков: кратко
        описывает ситуацию, предлагает следующий шаг и поля карточки. Решения
        принимает менеджер — помощник ничего не меняет сам.
      </p>
      <ErrorAlert message={info.error || save.error} onRetry={info.reload} />
      {!data ? (
        <LoadingState />
      ) : !data.configured ? (
        <p className="small muted">
          Провайдер ИИ не настроен на сервере CRM. Администратор сервера
          указывает его в переменных CRM_AI_* (локальная Ollama, OpenAI или
          Anthropic).
        </p>
      ) : (
        <div className="auth-form">
          <p>
            Провайдер: <strong>{data.provider}</strong>
            {data.transcription
              ? " · распознавание звонков подключено"
              : " · распознавание звонков не настроено"}
          </p>
          <label className="confirmation-check">
            <input
              type="checkbox"
              checked={data.enabled}
              disabled={save.busy}
              onChange={(e) => toggle("enabled", e.target.checked)}
            />
            Включить помощника для сотрудников компании
          </label>
          {data.external && (
            <>
              <div className="alert">
                Это внешний сервис: история обращения уходит за пределы сервера
                CRM. Перед отправкой телефоны, почта и имена из карточки
                заменяются метками, но в тексте переписки могут остаться
                сведения о здоровье. Включайте, только если это допускают ваши
                договоры с клиентами и закон о персональных данных.
              </div>
              <label className="confirmation-check">
                <input
                  type="checkbox"
                  checked={data.allow_external}
                  disabled={save.busy}
                  onChange={(e) => toggle("allow_external", e.target.checked)}
                />
                Разрешаю отправлять обезличенную историю внешнему провайдеру
              </label>
            </>
          )}
        </div>
      )}
    </article>
  );
}
