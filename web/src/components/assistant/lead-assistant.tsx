"use client";
import { useRef } from "react";
import Link from "next/link";
import { Sparkles } from "lucide-react";
import { api, upload } from "@/lib/api";
import type {
  AssistantInfo,
  AssistantResult,
  AssistantRun,
  LeadRecord,
  PipelineMeta,
} from "@/lib/types";
import { useInterval } from "@/lib/use-interval";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert } from "@/components/ui/feedback";
import { useCompany } from "@/components/workspace/company-context";

const ERRORS: Record<string, string> = {
  refused: "Модель отказалась разбирать эту историю.",
  connection: "Сервис ИИ недоступен. Попробуйте позже.",
  rate_limited: "Сервис ИИ перегружен. Попробуйте позже.",
  too_long: "История слишком длинная для разбора.",
  invalid_json: "Модель вернула неполный ответ.",
  unavailable: "Помощник выключен в настройках компании.",
  transcription_unavailable: "Распознавание звонков не настроено.",
  empty_transcript: "Не удалось распознать речь в записи.",
  attempts_exhausted: "Не получилось после нескольких попыток.",
};
const ACTIVE = ["pending", "sending", "retry"];

type Suggestion = { field: keyof AssistantResult; label: string };

/** Поля, которые помощник предлагает изменить в обращении. */
function suggestions(
  result: AssistantResult,
  lead: LeadRecord,
  meta: PipelineMeta,
): Suggestion[] {
  const label = (choices: { value: string; label: string }[], value: string) =>
    choices.find((c) => c.value === value)?.label || value;
  const items: Suggestion[] = [];
  if (result.addiction && result.addiction !== lead.addiction)
    items.push({
      field: "addiction",
      label: `Зависимость: ${label(meta.addictions, result.addiction)}`,
    });
  if (result.readiness && result.readiness !== lead.readiness)
    items.push({
      field: "readiness",
      label: `Готовность: ${label(meta.readiness, result.readiness)}`,
    });
  if (result.urgent && !lead.urgent)
    items.push({ field: "urgent", label: "Отметить как срочное" });
  return items;
}

function Result({
  run,
  lead,
  meta,
  onApplied,
}: {
  run: AssistantRun;
  lead: LeadRecord;
  meta: PipelineMeta;
  onApplied: () => void;
}) {
  const { root } = useCompany();
  const { busy, error, run: apply } = useMutation(onApplied);
  const result = run.result as AssistantResult;
  const proposed = suggestions(result, lead, meta);
  return (
    <div className="assistant-result">
      <ErrorAlert message={error} />
      {result.summary && <p>{result.summary}</p>}
      {result.next_step && (
        <p>
          <strong>Следующий шаг:</strong> {result.next_step}
        </p>
      )}
      {result.risks.length > 0 && (
        <ul>
          {result.risks.map((risk) => (
            <li key={risk}>{risk}</li>
          ))}
        </ul>
      )}
      {proposed.length > 0 && (
        <div className="assistant-suggestions">
          <span className="small muted">Помощник предлагает:</span>
          {proposed.map((s) => (
            <span key={s.field} className="subtle-pill">
              {s.label}
            </span>
          ))}
          <button
            className="button secondary"
            disabled={busy}
            onClick={() =>
              void apply(() =>
                api(`${root}/leads/${lead.id}`, {
                  version: lead.version,
                  ...Object.fromEntries(
                    proposed.map((s) => [s.field, result[s.field]]),
                  ),
                }),
              )
            }
          >
            Применить
          </button>
        </div>
      )}
      <small className="muted">
        Разбор ИИ ({run.kind_label.toLowerCase()}, {run.model}). Проверьте перед
        действиями: модель может ошибаться.
      </small>
    </div>
  );
}

export function LeadAssistant({
  lead,
  meta,
  onChanged,
}: {
  lead: LeadRecord;
  meta: PipelineMeta;
  onChanged: () => void;
}) {
  const { root, base, can } = useCompany();
  const info = useResource<AssistantInfo>(`${root}/assistant`);
  const path = `${root}/leads/${lead.id}/assistant`;
  const runs = useResource<{ items: AssistantRun[] }>(path);
  const request = useMutation(runs.reload);
  const fileInput = useRef<HTMLInputElement>(null);
  const latest = runs.data?.items[0];
  const working = Boolean(latest && ACTIVE.includes(latest.status));
  // Пока модель думает, результат подтягивается сам.
  useInterval(runs.reload, working ? 4000 : null);
  if (!info.data?.configured) return null;
  const settings = info.data;
  return (
    <article className="card sales-section assistant-card">
      <h3>
        <Sparkles size={16} aria-hidden /> ИИ-помощник
      </h3>
      {!settings.can_analyze ? (
        <p className="small muted">
          {settings.enabled
            ? "Провайдер внешний — нужно согласие компании на отправку обезличенной истории."
            : "Помощник выключен."}{" "}
          {can("manage_ai") && (
            <Link href={`${base}/settings/assistant`}>Открыть настройки</Link>
          )}
        </p>
      ) : (
        <>
          <p className="card-intro">
            Разбирает историю, переписку и запись звонка: кратко описывает
            ситуацию и предлагает следующий шаг. Телефоны, почта и имена
            скрываются перед отправкой в модель.
          </p>
          <ErrorAlert message={request.error || runs.error} />
          <div className="task-actions">
            <button
              className="button secondary"
              disabled={request.busy || working}
              onClick={() => void request.run(() => api(`${path}/analyze`, {}))}
            >
              Разобрать историю
            </button>
            {settings.can_analyze_calls && (
              <>
                <button
                  className="button secondary"
                  disabled={request.busy || working}
                  onClick={() => fileInput.current?.click()}
                >
                  Разобрать запись звонка
                </button>
                <input
                  ref={fileInput}
                  type="file"
                  hidden
                  accept=".mp3,.m4a,.wav,.ogg,.oga,.opus,.webm,.mp4,audio/*"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (!file) return;
                    const form = new FormData();
                    form.append("audio", file);
                    void request.run(() => upload(`${path}/call`, form));
                  }}
                />
              </>
            )}
          </div>
        </>
      )}
      {latest &&
        (working ? (
          <p className="small muted" role="status">
            ИИ разбирает {latest.kind === "call" ? "звонок" : "историю"}…
          </p>
        ) : latest.status === "failed" ? (
          <p className="small danger-text">
            {ERRORS[latest.error] || "Разбор не выполнен."}
          </p>
        ) : (
          <Result run={latest} lead={lead} meta={meta} onApplied={onChanged} />
        ))}
    </article>
  );
}
