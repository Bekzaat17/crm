"use client";
import { fromLocalInput } from "@/lib/format";
import { useRef, useState } from "react";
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
  unavailable:
    "Запрос недоступен. Проверьте актуальность карточки, настройки и лимиты.",
  wait_expired:
    "Истекло время ожидания. Проверьте журнал расходов перед новым запросом.",
  reconciliation: "Расход уточняется. Не повторяйте запрос до сверки.",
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

function TaskProposal({ title }: { title: string }) {
  const [selected, setSelected] = useState(false);
  return (
    <>
      <label className="confirmation-check">
        <input
          type="checkbox"
          checked={selected}
          onChange={(e) => setSelected(e.target.checked)}
        />
        Создать задачу
      </label>
      {selected && (
        <>
          <label>
            Что сделать
            <input
              name="title"
              required
              maxLength={240}
              defaultValue={title.slice(0, 240)}
              pattern=".*\S.*"
            />
          </label>
          <label>
            Срок
            <input name="due" type="datetime-local" required />
          </label>
        </>
      )}
    </>
  );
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
      {result.search_mode === "fallback" && (
        <p className="small muted">
          Справка подобрана только по словам. Проверьте условия вручную.
        </p>
      )}
      {result.sources?.length ? (
        <p className="small muted">
          Материалы центра · {result.sources.join(", ")}
        </p>
      ) : null}
      {!run.undone && result.automatic?.map((item) => <p key={item}>{item}</p>)}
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
      {run.applied &&
        !run.undone &&
        run.applied_version === lead.version &&
        proposed
          .filter((s) => run.remaining?.includes(s.field))
          .map((s) => (
            <button
              type="button"
              className="text-button"
              key={s.field}
              disabled={busy}
              onClick={() =>
                void apply(() =>
                  api(`${root}/leads/${lead.id}/assistant/${run.id}/apply`, {
                    version: lead.version,
                    fields: [s.field],
                  }),
                )
              }
            >
              Подтвердить · {s.label}
            </button>
          ))}
      {run.applied ? (
        run.undone ? (
          <p>Изменения отменены</p>
        ) : (
          <button
            className="button secondary"
            disabled={busy}
            onClick={() =>
              void apply(() =>
                api(`${root}/leads/${lead.id}/assistant/${run.id}/apply`, {
                  version: run.applied_version ?? lead.version,
                  undo: true,
                }),
              )
            }
          >
            Отменить изменения
          </button>
        )
      ) : run.source_version !== lead.version ? (
        <p className="small muted">
          Карточка изменилась. Для применения нужен новый разбор.
        </p>
      ) : (
        <form
          className="auth-form"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const title = String(form.get("title") || "").trim();
            const when = String(form.get("due") || "");
            if ((title || when) && (!title || !when)) {
              return;
            }
            void apply(() =>
              api(`${root}/leads/${lead.id}/assistant/${run.id}/apply`, {
                version: lead.version,
                fields: form.getAll("field"),
                contacted: form.has("contacted"),
                task: title
                  ? { title, due_at: fromLocalInput(when) }
                  : undefined,
              }),
            );
          }}
        >
          {proposed.map((s) => (
            <label className="confirmation-check" key={s.field}>
              <input type="checkbox" name="field" value={s.field} />
              {s.label}
            </label>
          ))}
          {run.contacted && (
            <label className="confirmation-check">
              <input type="checkbox" name="contacted" />
              Перевести на этап «Связались» по двусторонней переписке
            </label>
          )}
          {lead.stage_kind === "open" &&
            lead.contact_target !== "none" &&
            result.next_step && <TaskProposal title={result.next_step} />}
          {(proposed.length > 0 ||
            run.contacted ||
            (lead.stage_kind === "open" &&
              lead.contact_target !== "none" &&
              result.next_step)) && (
            <button className="button secondary" disabled={busy}>
              Применить выбранное
            </button>
          )}
        </form>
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
  const request = useMutation(() => {
    runs.reload();
    info.reload();
  });
  const fileInput = useRef<HTMLInputElement>(null);
  const latest = runs.data?.items[0];
  const working = Boolean(latest && ACTIVE.includes(latest.status));
  // Пока модель думает, результат подтягивается сам.
  useInterval(
    () => {
      runs.reload();
      info.reload();
    },
    working
      ? 4000
      : info.data?.features.background && info.data.can_analyze
        ? 30000
        : null,
  );
  if (!info.data?.configured) return null;
  const settings = info.data;
  const unavailable =
    !settings.can_analyze &&
    !settings.can_analyze_calls &&
    !settings.features.quality;
  if (unavailable && !latest && !runs.error && !can("manage_ai")) return null;
  return (
    <article className="card sales-section assistant-card">
      <h3>
        <Sparkles size={16} aria-hidden /> ИИ-помощник
      </h3>
      {unavailable ? (
        <p className="small muted">
          {!settings.allowed.includes("analysis")
            ? "Разбор обращений недоступен по тарифу."
            : settings.enabled && settings.external && !settings.allow_external
              ? "Для внешней модели нужно согласие компании."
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
          <p className="small muted">
            Доступно {settings.budget.balance} кр. · Мой расход за месяц{" "}
            {settings.budget.used.employee} из {settings.budget.limits.employee}
          </p>
          {settings.call_metered && settings.can_analyze_calls && (
            <p className="small muted">
              Аудио передаётся внешнему сервису целиком. Загружайте запись
              только при наличии разрешения.
            </p>
          )}
          <ErrorAlert message={request.error || runs.error} />
          <div className="task-actions">
            {settings.can_analyze && (
              <button
                className="button secondary"
                disabled={
                  request.busy || working || !settings.budget.prices.analysis
                }
                onClick={() =>
                  void request.run(() =>
                    api(`${path}/analyze`, {
                      operation: crypto.randomUUID(),
                      credits: settings.budget.prices.analysis,
                    }),
                  )
                }
              >
                Разобрать историю ·{" "}
                {settings.budget.prices.analysis != null
                  ? "до " + settings.budget.prices.analysis + " кр."
                  : "стоимость не задана"}
              </button>
            )}
            {settings.features.quality && (
              <button
                className="button secondary"
                disabled={
                  working || request.busy || !settings.budget.prices.quality
                }
                onClick={() =>
                  void request.run(() =>
                    api(path + "/analyze", {
                      kind: "quality",
                      operation: crypto.randomUUID(),
                      credits: settings.budget.prices.quality,
                    }),
                  )
                }
              >
                Контроль качества ·{" "}
                {settings.budget.prices.quality != null
                  ? "до " + settings.budget.prices.quality + " кр."
                  : "стоимость не задана"}
              </button>
            )}
            {settings.can_analyze_calls && (
              <>
                <button
                  className="button secondary"
                  disabled={request.busy || working}
                  onClick={() => fileInput.current?.click()}
                >
                  Разобрать запись звонка ·{" "}
                  {settings.call_metered
                    ? "по длительности"
                    : settings.budget.prices.call == null
                      ? "стоимость не задана"
                      : settings.budget.prices.call + " кр."}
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
                    void request.run(async () => {
                      if (settings.call_metered) {
                        form.append("quote", "1");
                        const quote = await upload<{
                          credits: number;
                          seconds: number;
                        }>(path + "/call", form);
                        if (
                          !confirm(
                            "Длительность " +
                              quote.seconds +
                              " с. Резерв до " +
                              quote.credits +
                              " кр. Продолжить?",
                          )
                        )
                          return;
                        form.delete("quote");
                        form.append("operation", crypto.randomUUID());
                        form.append("max_credits", String(quote.credits));
                      }
                      await upload(path + "/call", form);
                    });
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
            {latest.status === "retry" && latest.error === "capacity"
              ? "Ждём свободную модель. Повторный запрос не нужен."
              : latest.status === "retry" && latest.error === "reconciliation"
                ? "Ждём сверку расходов. Кредиты зарезервированы."
                : latest.kind === "call"
                  ? "ИИ разбирает звонок…"
                  : "ИИ разбирает историю…"}
          </p>
        ) : latest.status === "failed" ? (
          <p className="small danger-text">
            {ERRORS[latest.error] || "Разбор не выполнен."}
          </p>
        ) : (
          <Result
            key={latest.id}
            run={latest}
            lead={lead}
            meta={meta}
            onApplied={() => {
              runs.reload();
              onChanged();
            }}
          />
        ))}
    </article>
  );
}
