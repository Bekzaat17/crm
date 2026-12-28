"use client";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { useMutation } from "@/lib/use-mutation";
import { Dialog } from "@/components/ui/dialog";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";

import {
  amount,
  PriceExample,
  Pricing,
  tokenRates,
  type Profile,
  type CatalogModel,
} from "./ai-pricing";
type Config = {
  version: number;
  default: string;
  stop: boolean;
  overrides: Record<string, string>;
  limits: Record<string, number>;
};
type Routes = {
  profiles: Profile[];
  catalog: CatalogModel[];
  minimum_multiplier: number;
  config: Config;
  kinds: Record<string, string>;
  consent: boolean;
  health: {
    stopped: boolean;
    disputed: number;
    blocked: string[];
    waiting: number;
    capacity: number;
    held: number;
    expired: number;
    fallback: number;
    vectors: number;
    profiles: {
      profile: string;
      cost: number;
      calls: number;
      active: number;
      inputs: number;
      outputs: number;
      cached: number;
      unpriced: number;
    }[];
  };
};

function label(p: Profile) {
  if (p.version)
    return (
      p.version +
      " · OpenAI" +
      (p.connection === "system" ? "" : " · " + p.connection)
    );
  const name = p.id === "system" ? "Системный профиль" : p.id;
  return p.model
    ? [p.model, name, p.external ? "Внешняя" : "Локальная"].join(" · ")
    : name + " · Нет подключения";
}
function Diagnostics({
  data,
  refresh,
  loading,
}: {
  data: Routes;
  refresh: () => void;
  loading: boolean;
}) {
  const h = data.health;
  const stats = [
    ["В очереди", h.waiting],
    ["Ждут свободного места", h.capacity],
    ["Ждут сверки", h.held],
    ["Истёк срок выполнения", h.expired],
    ["Векторы базы знаний", h.vectors],
    ["Поиск по словам вместо ИИ сегодня", h.fallback],
  ] as const;
  return (
    <div className="ai-content">
      <div className="ai-between">
        <h3>Состояние компании</h3>
        <button
          className="text-button"
          type="button"
          onClick={refresh}
          disabled={loading}
        >
          <RefreshCw size={15} />
          {loading ? "Обновляем…" : "Обновить"}
        </button>
      </div>
      {h.disputed > 0 && (
        <p className="alert">
          На платформе требуют сверки {h.disputed} операций. Затронутые аккаунты
          — {h.blocked.join(", ")}.
        </p>
      )}
      <dl className="ai-stats">
        {stats.map(([key, n]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{n}</dd>
          </div>
        ))}
      </dl>
      <h3>Расходы компании сегодня</h3>
      {!h.profiles.length && <p>Сегодня запросов ещё не было.</p>}
      {h.profiles.map((p) => (
        <div className="ai-detail" key={p.profile}>
          <strong>{p.profile}</strong>
          <span>Запросов · {p.calls}</span>
          <span>В работе · {p.active}</span>
          <b>Учтено · {amount(p.cost)}</b>
          <span>
            Токены · вход {p.inputs.toLocaleString("ru")} (из них из кэша{" "}
            {p.cached.toLocaleString("ru")}) · выход{" "}
            {p.outputs.toLocaleString("ru")}
          </span>
          {p.unpriced > 0 && <span>Ещё без суммы · {p.unpriced}</span>}
        </div>
      ))}
      <h3>Бюджеты на все компании</h3>
      <p>
        Эти ограничения задаются на сервере и действуют суммарно для всех
        компаний.
      </p>
      {data.profiles
        .filter((p) => !p.version)
        .map((p) => (
          <div className="ai-detail" key={p.id}>
            <strong>{label(p)}</strong>
            {p.limits.parallel ? (
              <>
                <span>В день · {amount(p.limits.day_cap)}</span>
                <span>В месяц · {amount(p.limits.month_cap)}</span>
                <span>Одновременно · {p.limits.parallel}</span>
              </>
            ) : (
              <span>Отдельных лимитов нет</span>
            )}
          </div>
        ))}
    </div>
  );
}

function ModelSelect({
  profiles,
  value,
  change,
  kind,
  title,
}: {
  profiles: Profile[];
  value: string;
  change: (value: string) => void;
  kind?: string;
  title: string;
}) {
  return (
    <select
      aria-label={title}
      value={value}
      onChange={(e) => change(e.target.value)}
    >
      {kind && <option value="">Как у компании</option>}
      <option value="off">Отключено</option>
      {value && value !== "off" && !profiles.some((p) => p.id === value) && (
        <option value={value} disabled>
          {value} · Профиль удалён
        </option>
      )}
      {profiles.map((p) => {
        const available = kind
          ? kind in p.prices
          : Object.keys(p.prices).length > 0;
        return (
          <option key={p.id} value={p.id} disabled={!available && !p.version}>
            {label(p)}
            {p.economics &&
              " · " + tokenRates(p.economics) + " за 1 млн (вход / выход)"}
            {!available && p.model
              ? p.version
                ? " · " +
                  (p.warning ??
                    (kind === "call"
                      ? "Нужен тариф распознавания"
                      : "Нет тарифа"))
                : " · Недоступно"
              : ""}
          </option>
        );
      })}
    </select>
  );
}

function Editor({
  data,
  refresh,
  loading,
  submit,
  busy,
  error,
  close,
}: {
  data: Routes;
  refresh: () => void;
  loading: boolean;
  submit: (config: Config) => void;
  busy: boolean;
  error: string;
  close: () => void;
}) {
  const { profiles, kinds, health } = data;
  const [initial] = useState(data.config);
  const [base, setBase] = useState(initial.default);
  const [stop, setStop] = useState(initial.stop);
  const [overrides, setOverrides] = useState(initial.overrides);
  const [limits, setLimits] = useState(initial.limits);
  const [tab, setTab] = useState<"settings" | "pricing" | "health">("settings");
  const primary = profiles.find((p) => p.id === base);
  const stale = initial.version !== data.config.version;
  function limit(key: string, title: string) {
    return (
      <input
        type="number"
        aria-label={"Месячный лимит · " + title}
        min={0}
        max={1000000}
        step={1}
        placeholder="Не задан"
        value={limits[key] ?? ""}
        onChange={(e) => {
          const next = { ...limits };
          if (e.target.value === "") delete next[key];
          else next[key] = Number(e.target.value);
          setLimits(next);
        }}
      />
    );
  }
  return (
    <>
      <div className="ai-tabs">
        <button
          type="button"
          aria-pressed={tab === "settings"}
          onClick={() => setTab("settings")}
        >
          Модели и лимиты
        </button>
        <button
          type="button"
          aria-pressed={tab === "pricing"}
          onClick={() => setTab("pricing")}
        >
          Цены и наценка
        </button>
        <button
          type="button"
          aria-pressed={tab === "health"}
          onClick={() => setTab("health")}
        >
          Диагностика и расходы
        </button>
      </div>
      {health.stopped && (
        <p className="alert">
          Расходы на ИИ остановлены на всей платформе. Проверьте финансовую
          сверку.
        </p>
      )}
      {tab === "pricing" ? (
        <Pricing
          profiles={profiles}
          catalog={data.catalog}
          minimum={data.minimum_multiplier}
          selected={base}
          choose={(id) => {
            setBase(id);
            setTab("settings");
          }}
        />
      ) : tab === "health" ? (
        <Diagnostics data={data} refresh={refresh} loading={loading} />
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit({
              version: initial.version,
              default: base,
              stop,
              limits,
              overrides: Object.fromEntries(
                Object.entries(overrides).filter(([, v]) => v),
              ),
            });
          }}
        >
          <div className="ai-content">
            <div className="ai-between">
              <h3>Общие настройки</h3>
              <label className="ai-pause">
                <input
                  type="checkbox"
                  checked={stop}
                  onChange={(e) => setStop(e.target.checked)}
                />
                Приостановить ИИ
              </label>
            </div>
            {stop && (
              <p className="alert">
                После сохранения новые и ожидающие задания будут заблокированы.
                Начатые запросы могут быть оплачены.
              </p>
            )}
            <div className="ai-defaults">
              <label>
                Основная модель
                <ModelSelect
                  title="Основная модель"
                  profiles={profiles}
                  value={base}
                  change={setBase}
                />
              </label>
              <label>
                Кредиты на месяц · вся компания{limit("company", "Компания")}
              </label>
            </div>
            <PriceExample profile={primary} />
            {primary?.warning && (
              <p className="alert">
                {primary.warning}. Выбор можно сохранить заранее. До подключения
                запросы не выполняются.
              </p>
            )}
            {!primary?.warning &&
              !profiles.some((p) => Object.keys(p.prices).length) && (
                <p className="alert">
                  Можно выбрать модели заранее. Для запуска подключите ключ и
                  тариф на сервере.{" "}
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => setTab("pricing")}
                  >
                    Сравнить цены моделей
                  </button>
                </p>
              )}
            <p className="ai-info">
              {data.consent
                ? "Компания разрешила обработку во внешних моделях."
                : "Внешние модели заработают после согласия компании на передачу данных."}{" "}
              Выбор модели сам по себе не включает помощника в CRM.
            </p>
            <h3>Настройки по задачам</h3>
            <p>
              «Как у компании» использует основную модель. Для каждой задачи
              можно выбрать другую версию. Авторазбор также заполняет карточку и
              создаёт задачи. Пустой лимит оставляет ограничения компании, а 0
              запрещает расход.
            </p>
            <div className="ai-row ai-heading" aria-hidden="true">
              <span>Задача и стоимость</span>
              <span>Модель</span>
              <span>Кредитов в месяц</span>
            </div>
            {Object.entries(kinds).map(([key, title]) => {
              const selected = overrides[key] || base;
              const p = profiles.find((item) => item.id === selected);
              const price = p?.prices[key];
              const reason = stop
                ? "ИИ приостановлен"
                : selected === "off"
                  ? "Отключено"
                  : limits.company === 0 || limits[key] === 0
                    ? "Лимит равен нулю"
                    : price === undefined
                      ? (p?.warning ??
                        (key === "call" && p?.version
                          ? "Нужно подключить распознавание речи и тариф на минуты"
                          : "Нет модели или тарифа для задачи"))
                      : p?.external && !data.consent
                        ? "Нет согласия на внешнюю обработку"
                        : "";
              return (
                <div className="ai-row" key={key}>
                  <div>
                    <strong>{title}</strong>
                    <small className={reason ? "ai-reason" : ""}>
                      {reason
                        ? [p?.version || p?.model, reason]
                            .filter(Boolean)
                            .join(" · ")
                        : `${p?.version || p?.model} · до ${price} кр.${key === "call" && p?.audio_minute ? " за первую минуту" : ""}`}
                    </small>
                  </div>
                  <ModelSelect
                    title={title}
                    kind={key}
                    profiles={profiles}
                    value={overrides[key] ?? ""}
                    change={(value) =>
                      setOverrides({ ...overrides, [key]: value })
                    }
                  />
                  <label>
                    <span>Кредитов в месяц</span>
                    {limit(key, title)}
                  </label>
                </div>
              );
            })}
            <p>
              При смене модели задания в очереди сохраняют прежний профиль.
              Отключение задачи отменяет ожидающие вызовы.
            </p>
          </div>
          <footer>
            {stale ? (
              <p className="alert">
                Настройки изменились. Закройте окно и откройте его заново.
              </p>
            ) : (
              <ErrorAlert message={error} />
            )}
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                onClick={close}
                disabled={busy}
              >
                Отмена
              </button>
              <button
                className="button primary"
                disabled={busy || loading || stale}
              >
                {busy ? "Сохраняем…" : "Сохранить настройки"}
              </button>
            </div>
          </footer>
        </form>
      )}
    </>
  );
}

export function AIRouter({
  company,
  onClose,
  onDone,
}: {
  company: { name: string; id: string };
  onClose: () => void;
  onDone: () => void;
}) {
  const path = "platform/companies/" + company.id + "/ai-router";
  const routes = useResource<Routes>(path);
  const save = useMutation(onDone);
  return (
    <Dialog title="Настройки ИИ" onClose={() => !save.busy && onClose()}>
      <div className="ai-router">
        <strong className="ai-company">{company.name}</strong>
        <ErrorAlert message={routes.error} onRetry={routes.reload} />
        {routes.data ? (
          <Editor
            data={routes.data}
            refresh={routes.reload}
            loading={routes.loading}
            submit={(config) => void save.run(() => api(path, config))}
            busy={save.busy}
            error={save.error}
            close={onClose}
          />
        ) : (
          !routes.error && <LoadingState />
        )}
      </div>
    </Dialog>
  );
}
