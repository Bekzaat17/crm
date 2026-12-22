"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { useMutation } from "@/lib/use-mutation";
import { Dialog } from "@/components/ui/dialog";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";

type Profile = {
  id: string;
  model: string;
  provider: string;
  external: boolean;
  prices: Record<string, number>;
  limits: Partial<Record<"day_cap" | "month_cap" | "parallel", number>>;
};
type Config = {
  version: number;
  default: string;
  stop: boolean;
  overrides: Record<string, string>;
  limits: Record<string, number>;
};
type Routes = {
  profiles: Profile[];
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
    }[];
  };
};

function label(p: Profile) {
  return p.model
    ? [p.id, p.model, p.external ? "Внешняя" : "Локальная"].join(" · ")
    : p.id + " · Нет подключения";
}
function amount(value?: number) {
  return value === undefined
    ? "—"
    : (value / 1_000_000).toLocaleString("ru", { maximumFractionDigits: 6 }) +
        " ₸";
}

function Editor({
  data,
  path,
  onDone,
}: {
  data: Routes;
  path: string;
  onDone: () => void;
}) {
  const { config, kinds, profiles } = data;
  const [base, setBase] = useState(config.default);
  const [overrides, setOverrides] = useState(config.overrides);
  const [stop, setStop] = useState(config.stop);
  const save = useMutation(onDone);
  const options = (value: string, kind?: string) => (
    <>
      {kind && <option value="">Как у компании</option>}
      <option value="off">Отключено</option>
      {value && value !== "off" && !profiles.some((p) => p.id === value) && (
        <option value={value} disabled>
          {value} · Профиль удалён
        </option>
      )}
      {profiles.map((p) => (
        <option
          key={p.id}
          value={p.id}
          disabled={kind ? !p.prices[kind] : !Object.keys(p.prices).length}
        >
          {label(p)}
        </option>
      ))}
    </>
  );
  function limit(key: string, title: string) {
    return (
      <input
        aria-label={"Лимит · " + title}
        type="number"
        name={"limit_" + key}
        min="0"
        step="1"
        max="1000000"
        placeholder="Без доп. лимита"
        defaultValue={config.limits[key] ?? ""}
      />
    );
  }
  return (
    <form
      className="auth-form"
      style={{ minWidth: 0, overflowWrap: "anywhere" }}
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const limits: Record<string, number> = {};
        for (const k of ["company", ...Object.keys(kinds)]) {
          const value = form.get("limit_" + k);
          if (value !== null && value !== "") limits[k] = Number(value);
        }
        void save.run(() =>
          api(path, {
            version: config.version,
            default: base,
            stop,
            limits,
            overrides: Object.fromEntries(
              Object.entries(overrides).filter(([, v]) => v),
            ),
          }),
        );
      }}
    >
      <label className="confirmation-check">
        <input
          type="checkbox"
          checked={stop}
          onChange={(e) => setStop(e.target.checked)}
        />
        Остановить ИИ компании
      </label>
      {stop && (
        <p className="alert">
          После сохранения новые вызовы и ожидающие задания будут заблокированы.
          Уже начатые вызовы могут быть оплачены.
        </p>
      )}
      <label>
        Основная модель
        <select
          style={{ minWidth: 0, width: "100%" }}
          value={base}
          onChange={(e) => setBase(e.target.value)}
        >
          {options(base)}
        </select>
      </label>
      {!profiles.some((p) => Object.keys(p.prices).length) && (
        <p className="alert">
          Нет доступных моделей. Настройте на сервере профили и тарифы ИИ.
        </p>
      )}
      <label>
        Лимит компании в кредитах на месяц{limit("company", "Компания")}
      </label>
      <span className="small muted">
        Пустое поле сохраняет действующие ограничения центра. Ноль блокирует
        расход. Назначение модели не включает агента. Внешняя обработка{" "}
        {data.consent ? "разрешена центром" : "требует согласия центра"}.
      </span>
      <details>
        <summary>Бюджеты профилей на все компании</summary>
        {profiles.map((p) => (
          <p key={p.id} className="small">
            <strong>{label(p)}</strong>
            <br />
            {p.limits.parallel ? (
              <>
                День · {amount(p.limits.day_cap)} · Месяц ·{" "}
                {amount(p.limits.month_cap)} · Одновременно ·{" "}
                {p.limits.parallel}
              </>
            ) : (
              "Отдельные лимиты профиля не настроены"
            )}
          </p>
        ))}
      </details>
      <h3>Модели и месячные лимиты агентов</h3>
      <span className="small muted">
        Заполнение карточки и задачи используют авторазбор. Ожидающие задания
        сохраняют исходный профиль. Отключение отменяет их до следующего вызова.
      </span>
      {Object.entries(kinds).map(([key, title]) => {
        const selected = overrides[key] || base;
        const p = profiles.find((item) => item.id === selected);
        const price = p?.prices[key];
        return (
          <div key={key} style={{ minWidth: 0 }}>
            <strong>{title}</strong>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(0, 1fr) minmax(0, 36%)",
                gap: 8,
                marginBlock: 6,
              }}
            >
              <select
                style={{ width: "100%", minWidth: 0 }}
                aria-label={title}
                value={overrides[key] ?? ""}
                onChange={(e) =>
                  setOverrides({ ...overrides, [key]: e.target.value })
                }
              >
                {options(overrides[key], key)}
              </select>
              {limit(key, title)}
            </div>
            <span className="small muted">
              {stop || selected === "off" ? (
                "Отключено"
              ) : !price ? (
                "Нет совместимой модели или тарифа"
              ) : (
                <>
                  {p?.model} · до {price} кр.
                  {key === "call" && p?.limits.parallel
                    ? " за первую минуту"
                    : ""}
                  {p?.external && !data.consent ? " · Нет согласия" : ""}
                </>
              )}
            </span>
          </div>
        );
      })}
      <ErrorAlert message={save.error} />
      <button className="button primary" disabled={save.busy}>
        {save.busy ? "Сохраняем…" : "Сохранить маршруты"}
      </button>
    </form>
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
  return (
    <Dialog title="AI Router" onClose={onClose}>
      <p className="card-intro">{company.name}</p>
      {routes.error ? (
        <ErrorAlert message={routes.error} onRetry={routes.reload} />
      ) : routes.data ? (
        <>
          <section aria-label="Диагностика ИИ">
            {routes.data.health.stopped && (
              <p className="alert">
                Платформа остановила расход ИИ. Проверьте финансовую сверку.
              </p>
            )}
            {routes.data.health.disputed > 0 && (
              <p className="alert">
                На сверке по платформе · {routes.data.health.disputed}. Аккаунты
                · {routes.data.health.blocked.join(", ")}
              </p>
            )}
            <strong>Очередь компании · {routes.data.health.waiting}</strong>
            <p>
              Ожидают слот · {routes.data.health.capacity} · Сверку ·{" "}
              {routes.data.health.held} · Просрочено аренд ·{" "}
              {routes.data.health.expired}
            </p>
            <p>
              Векторов в базе · {routes.data.health.vectors} · Переходов на
              поиск по словам сегодня · {routes.data.health.fallback}
            </p>
            {routes.data.health.profiles.map((p) => (
              <p key={p.profile}>
                {p.profile} · вызовов сегодня {p.calls} · выполняется {p.active}{" "}
                · расход {amount(p.cost)}
              </p>
            ))}
            <button
              className="text-button"
              type="button"
              onClick={routes.reload}
            >
              Обновить состояние
            </button>
          </section>
          <Editor data={routes.data} path={path} onDone={onDone} />
        </>
      ) : (
        <LoadingState />
      )}
    </Dialog>
  );
}
