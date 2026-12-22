"use client";
import { useState } from "react";
import { useCompany } from "@/components/workspace/company-context";
import { useResource } from "@/lib/use-resource";
import { formatDateTime } from "@/lib/format";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";

type Amounts = { spent: number; held: number; returned: number };
type Journal = {
  count: number;
  month: string;
  people: [string, string][];
  kinds: [string, string][];
  totals: Amounts & {
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    seconds: number;
  };
  items: (Amounts & {
    id: string;
    at: string;
    feature: string;
    profile: string;
    actor: string;
    status: string;
    parts: {
      stage: string;
      model: string;
      attempt: number;
      inputs: number | null;
      outputs: number | null;
      cached: number | null;
      seconds: number;
      state: string;
    }[];
  })[];
};
const stages: Record<string, string> = {
  error: "Ошибка",
  verified: "Сверено",
  pending: "В обработке",
  unknown: "На сверке",
  excess: "На сверке",
  done: "Завершено",
};
const n = (v: number | null) => (v === null ? "—" : v.toLocaleString("ru"));
const duration = (v: number) => Math.floor(v / 60) + " мин " + (v % 60) + " с";
export function UsageJournal() {
  const { root } = useCompany();
  const [filter, setFilter] = useState({ month: "", kind: "", employee: "" });
  const [page, setPage] = useState(1);
  const query = new URLSearchParams({ ...filter, page: String(page) });
  if (!filter.month) query.delete("month");
  const { data, error, reload, loading } = useResource<Journal>(
    root + "/assistant/usage?" + query,
  );
  function change(k: keyof typeof filter, v: string) {
    setPage(1);
    setFilter({
      ...filter,
      [k]: v,
      ...(k === "month" ? { employee: "" } : {}),
    });
  }
  const t = data?.totals;
  return (
    <article className="card sales-section">
      <div className="section-title">
        <h2>Расходы ИИ</h2>
        <button className="text-button" onClick={reload} disabled={loading}>
          Обновить
        </button>
      </div>
      <p className="small muted">
        Месяц резерва по времени Алматы. Кэш входит во входящие токены. Прочерк
        означает, что провайдер не передал данные. Итоги по токенам включают
        только известные значения.
      </p>
      <div className="form-grid">
        <label>
          Месяц
          <input
            type="month"
            value={filter.month || data?.month || ""}
            onChange={(e) => change("month", e.target.value)}
          />
        </label>
        <label>
          Сотрудник
          <select
            aria-label="Сотрудник"
            value={filter.employee}
            onChange={(e) => change("employee", e.target.value)}
          >
            <option value="">Все сотрудники</option>
            {data?.people.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Функция
          <select
            aria-label="Функция"
            value={filter.kind}
            onChange={(e) => change("kind", e.target.value)}
          >
            <option value="">Все функции</option>
            {data?.kinds.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <ErrorAlert message={error} />
      {!data && loading && <LoadingState />}
      {data && t && (
        <>
          <div className="form-grid">
            {[
              ["Списано", n(t.spent) + " кр."],
              ["В резерве", n(t.held) + " кр."],
              ["Возвращено", n(t.returned) + " кр."],
              ["Токены на входе", n(t.input_tokens)],
              ["Из них в кэше", n(t.cached_tokens)],
              ["Токены на выходе", n(t.output_tokens)],
              ["Аудио", duration(t.seconds)],
            ].map(([label, val]) => (
              <div key={label}>
                <div className="small muted">{label}</div>
                <strong>{val}</strong>
              </div>
            ))}
          </div>
          <h3>Операции · {n(data.count)}</h3>
          {!data.count && (
            <p className="muted">По выбранным условиям расходов нет.</p>
          )}
          {data.items.map((row) => (
            <section
              key={row.id}
              className="sales-section"
              style={{ overflowWrap: "anywhere" }}
            >
              <div className="section-title">
                <strong>{row.feature}</strong>{" "}
                <span className="small muted">{row.profile}</span>
                <span className="subtle-pill">{row.status}</span>
              </div>
              <span className="small muted">
                {formatDateTime(row.at)} · {row.actor}
              </span>
              <div>
                Списано {n(row.spent)} кр. · В резерве {n(row.held)} · Возврат{" "}
                {n(row.returned)}
              </div>
              {row.parts.map((p, i) => (
                <div className="small" key={i}>
                  {p.stage} · {p.model} · Попытка {p.attempt} ·{" "}
                  {p.seconds ? (
                    duration(p.seconds)
                  ) : (
                    <>
                      Вход {n(p.inputs)} · Кэш {n(p.cached)} · Выход{" "}
                      {n(p.outputs)}
                    </>
                  )}{" "}
                  · {stages[p.state] ?? "На проверке"}
                </div>
              ))}
            </section>
          ))}
          {data.count > 25 && (
            <div className="row-actions">
              <button
                className="button secondary"
                disabled={page === 1}
                onClick={() => setPage(page - 1)}
              >
                Назад
              </button>
              <span>
                {page} из {Math.ceil(data.count / 25)}
              </span>
              <button
                className="button secondary"
                disabled={page * 25 >= data.count}
                onClick={() => setPage(page + 1)}
              >
                Далее
              </button>
            </div>
          )}
        </>
      )}
    </article>
  );
}
