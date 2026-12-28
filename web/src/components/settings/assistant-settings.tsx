"use client";
import { useState } from "react";
import { AgentBuilder, agents } from "./agent-builder";
import { libraryData } from "./knowledge-tools";
import { api, upload } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { AssistantInfo, AssistantRun, CreditScope } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { useCompany } from "@/components/workspace/company-context";

const features: Record<string, string> = {
  analysis: "Разбор истории",
  draft: "Черновики",
  call: "Разбор звонков",
  fill: "Заполнение полей после подтверждения",
  quality: "Контроль качества переписки",
  summary: "Сводка руководителя",
  auto: "Автоответ на приветствие в WhatsApp",
  report: "Отчёты RehubPro на русском и казахском",
};
const scopes: [CreditScope, string][] = [
  ["company", "Вся компания"],
  ["manager", "Ассистент менеджера"],
  ["consultant", "Консультант"],
  ["employee", "На одного сотрудника"],
];
function Usage({ budget }: { budget: AssistantInfo["budget"] }) {
  return (
    <>
      {scopes.map(([key, label]) => {
        const used = budget.used[key],
          limit = budget.limits[key];
        const percent = limit ? Math.floor((used / limit) * 100) : 100;
        return (
          <label key={key}>
            {label}
            <span className={percent >= 95 ? "danger-text" : "small muted"}>
              {key === "employee" ? "Мой расход" : "Использовано"} {used} из{" "}
              {limit}
              {percent >= 100
                ? " · Лимит исчерпан"
                : percent >= 95
                  ? " · Осталось не более 5%"
                  : percent >= 80
                    ? " · Осталось не более 20%"
                    : ""}
            </span>
            <input
              aria-label={label}
              name={key + "_limit"}
              type="number"
              required
              min="0"
              max="1000000"
              step="1"
              defaultValue={limit}
            />
          </label>
        );
      })}
    </>
  );
}
export function AssistantSettings() {
  const { root } = useCompany();
  const info = useResource<AssistantInfo>(root + "/assistant?history=1");
  const report = useResource<{ run: AssistantRun | null }>(
    root + "/assistant/summary",
  );
  const generate = useMutation(report.reload);
  const [saved, setSaved] = useState(false);
  const save = useMutation(() => {
    setSaved(true);
    info.reload();
  });
  const data = info.data;
  if (!data)
    return info.error ? (
      <ErrorAlert message={info.error} onRetry={info.reload} />
    ) : (
      <LoadingState />
    );
  const { budget } = data;
  function price(key: string) {
    const amount = budget.prices[key];
    return !data?.allowed.includes(key)
      ? "Недоступно по тарифу"
      : amount == null
        ? "Стоимость не задана"
        : "До " + amount + " кр. за запрос";
  }
  return (
    <article className="card ai-settings">
      <div className="section-title">
        <h2>ИИ и кредиты</h2>
        <strong className="subtle-pill">
          Баланс {budget.balance.toLocaleString("ru")} кр.
        </strong>
      </div>
      <p className="card-intro">
        {data.configured
          ? "Провайдер · " + data.provider + "."
          : "Провайдер не подключён. Можно заранее задать лимиты."}
        {!data.allowed.includes("analysis") && !data.allowed.includes("draft")
          ? " Чтобы включить ассистента и черновики, попросите администратора платформы подключить тариф. Баланс сам по себе не даёт доступ к этим функциям."
          : data.external &&
            " Для внешнего ИИ может потребоваться оплаченный пакет."}
      </p>
      <form
        className="auth-form"
        key={data.version}
        onChange={() => setSaved(false)}
        onSubmit={(event) => {
          event.preventDefault();
          setSaved(false);
          const values = new FormData(event.currentTarget);
          const limits = Object.fromEntries(
            scopes.map(([key]) => [
              key + "_limit",
              Number(values.get(key + "_limit")),
            ]),
          );
          void save.run(() =>
            upload(
              root + "/assistant/library/save",
              libraryData({
                version: data.version,
                ...limits,
                features: Object.fromEntries(
                  Object.keys({ ...features, ...agents })
                    .filter(
                      (k) =>
                        data.allowed.includes(k) &&
                        !["analysis", "draft"].includes(k),
                    )
                    .map((k) => [k, values.has("feature_" + k)]),
                ),
                feature_limits: Object.fromEntries(
                  Object.keys({ ...features, ...agents })
                    .filter((k) => values.has("limit_" + k))
                    .map((k) => [k, Number(values.get("limit_" + k))]),
                ),
                knowledge: JSON.parse(String(values.get("knowledge") ?? "[]")),
                enabled: data.allowed.includes("analysis")
                  ? values.has("enabled")
                  : data.enabled,
                consultant_enabled: data.allowed.includes("draft")
                  ? values.has("consultant_enabled")
                  : data.consultant_enabled,
                allow_external: values.has("allow_external"),
              }),
            ),
          );
        }}
      >
        {(data.external || data.allow_external) && (
          <div className="ai-consent">
            <p>
              Скрываем известные имена и контакты перед отправкой текста
              провайдеру. Другие чувствительные сведения могут остаться. Аудио
              передаётся целиком.
            </p>
            <label className="confirmation-check">
              <input
                type="checkbox"
                name="allow_external"
                defaultChecked={data.allow_external}
              />
              Разрешаю внешнюю обработку данных при наличии необходимых согласий
            </label>
          </div>
        )}
        <h3>Помощь менеджеру</h3>
        <label className="confirmation-check">
          <input
            type="checkbox"
            name="enabled"
            disabled={!data.allowed.includes("analysis")}
            defaultChecked={data.enabled}
          />
          Ассистент менеджера
        </label>
        <span className="small muted">
          Разбирает историю обращения и предлагает следующий шаг.{" "}
          <span className="ai-price">{price("analysis")}</span>
        </span>
        <label className="confirmation-check">
          <input
            type="checkbox"
            name="consultant_enabled"
            disabled={!data.allowed.includes("draft")}
            defaultChecked={data.consultant_enabled}
          />
          Черновики в расширении и WhatsApp в CRM
        </label>
        <span className="small muted">
          Менеджер проверяет и отправляет ответ вручную.{" "}
          <span className="ai-price">{price("draft")}</span>
        </span>
        <details>
          <summary>Агенты и база знаний</summary>
          <div className="auth-form">
            <AgentBuilder data={data} />
          </div>
        </details>
        <details>
          <summary>Звонки, отчёты и автоматизация</summary>
          <div className="auth-form">
            {Object.entries(features)
              .filter(([k]) => !["analysis", "draft"].includes(k))
              .map(([k, label]) => (
                <label className="confirmation-check" key={k}>
                  <input
                    type="checkbox"
                    name={"feature_" + k}
                    disabled={!data.allowed.includes(k)}
                    defaultChecked={
                      data.features[k] ??
                      ((k === "fill" && !data.external) ||
                        (k === "call" && data.can_analyze_calls))
                    }
                  />
                  {label}
                  {!data.allowed.includes(k)
                    ? " · Недоступно по тарифу"
                    : k === "auto"
                      ? " · Без ИИ, включите также у номера"
                      : k === "fill"
                        ? " · Бесплатно"
                        : k === "call" && data.call_metered
                          ? " · За каждую начатую минуту, до 25 минут"
                          : " · " + price(k)}
                </label>
              ))}
          </div>
        </details>
        <h3>Месячные лимиты в кредитах</h3>
        <span className="small muted">
          Учитываем резервы. Лимиты обновляются в начале месяца по времени
          Алматы. Чтобы запретить новые запросы, укажите 0.
        </span>
        <div className="form-grid">
          <Usage budget={budget} />
        </div>
        <details>
          <summary>Лимиты по функциям</summary>
          <div className="form-grid">
            {Object.entries(features)
              .filter(([k]) => !["fill", "auto"].includes(k))
              .map(([k, label]) => (
                <label key={k}>
                  {label}
                  <input
                    type="number"
                    required
                    min="0"
                    max="1000000"
                    name={"limit_" + k}
                    defaultValue={data.feature_limits[k] ?? 1000000}
                  />
                </label>
              ))}
          </div>
        </details>
        <div className="ai-save">
          <ErrorAlert message={save.error || info.error} />
          <button
            className="button primary"
            disabled={save.busy || info.loading}
          >
            {save.busy ? "Сохраняем…" : "Сохранить настройки"}
          </button>
          {saved && (
            <span role="status" className="small">
              Настройки сохранены
            </span>
          )}
        </div>
      </form>
      {data.features.summary && (
        <section className="sales-section">
          <h3>Сводка по компании</h3>
          <button
            className="button secondary"
            disabled={generate.busy || !budget.prices.summary}
            onClick={() =>
              void generate.run(() =>
                api(root + "/assistant/summary", {
                  operation: crypto.randomUUID(),
                  credits: budget.prices.summary,
                }),
              )
            }
          >
            Создать сводку · {price("summary")}
          </button>
          <button className="text-button" onClick={report.reload}>
            Обновить
          </button>
          <ErrorAlert message={generate.error || report.error} />
          {report.data?.run && (
            <p>
              {report.data.run.status_label} · {report.data.run.result.summary}{" "}
              {report.data.run.result.next_step}
            </p>
          )}
        </section>
      )}
      <details>
        <summary>Как списываются кредиты и как пополнить баланс</summary>
        <p>
          До запуска резервируем максимальную стоимость. Списываем за
          обработанные этапы, даже если следующий этап завершился ошибкой.
          Остаток возвращаем. Без подтверждения резерв сохраняется до сверки.
          Детали есть в разделе «Расходы ИИ».
        </p>
        <p>
          Пробные 100 кредитов начисляются один раз. Для внешнего ИИ может
          потребоваться оплаченный пакет. Для пополнения обратитесь к
          администратору сервиса. Пакеты от 1 000 кредитов.
        </p>
        <button className="button secondary" onClick={info.reload}>
          Обновить баланс
        </button>
        {budget.history?.map((e) => (
          <p className="small" key={e.id}>
            <strong>
              {e.label} {e.amount > 0 ? "+" : ""}
              {e.amount || ""}
            </strong>{" "}
            ·{" "}
            {[e.action, e.actor, formatDateTime(e.at)]
              .filter(Boolean)
              .join(" · ")}
          </p>
        ))}
      </details>
    </article>
  );
}
