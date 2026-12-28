"use client";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { BarList } from "./bar-list";
import { ConversionTable } from "./conversion-table";
import { Funnel } from "./funnel";
import { StatRow } from "./stat-row";
import { ColumnChart } from "./column-chart";
import { AnalyticsFilters, useAnalyticsFilters } from "./filters";
import { number, percent } from "./format";
import { SERIES, type Report } from "./types";

function Tiles({ totals }: { totals: Report["totals"] }) {
  const tiles: [string, string, string][] = [
    ["Обращения", number(totals.created), "Новые за период"],
    ["Поступили", number(totals.admitted), "Начали лечение"],
    ["Отказы", number(totals.refused), "Был отказ за период"],
    [
      "Конверсия",
      percent(totals.conversion),
      "Доля новых обращений с поступлением",
    ],
  ];
  return (
    <div className="kpi-grid">
      {tiles.map(([label, value, hint]) => (
        <article className="card kpi" key={label}>
          <span>{label}</span>
          <strong>{value}</strong>
          <small className="muted">{hint}</small>
        </article>
      ))}
    </div>
  );
}

const minutes = (value: number | null) =>
  value === null ? "—" : `${number(value)} мин`;

function Speed({ report }: { report: Report }) {
  const { response, time_to_admission: admission } = report;
  return (
    <article className="card chart-card">
      <div className="section-title">
        <h2>Скорость</h2>
      </div>
      <StatRow
        stats={[
          [minutes(response.median_minutes), "До первого действия сотрудника"],
          [
            percent(response.within_target),
            `В течение ${response.target_minutes} мин среди обработанных`,
          ],
          [number(response.waiting), "Без первого действия"],
          [
            admission.median_days === null
              ? "—"
              : `${number(admission.median_days)} дн`,
            "Обычно от обращения до поступления",
          ],
        ]}
      />
    </article>
  );
}

function Aftercare({ data }: { data: Report["aftercare"] }) {
  return (
    <article className="card chart-card">
      <div className="section-title">
        <h2>После выписки</h2>
      </div>
      <StatRow
        stats={[
          [number(data.active), "Сопровождаются сейчас"],
          [number(data.discharged), "Выписаны за период"],
          [percent(data.relapse_rate), "Срывы среди выписанных"],
          [number(data.relapses), "Срывов отмечено за период"],
          [number(data.readmitted), "Повторно поступили"],
          [number(data.referrals), "Пришли по рекомендации"],
        ]}
      />
    </article>
  );
}

function Team({ rows }: { rows: NonNullable<Report["team"]> }) {
  return (
    <article className="card table-card">
      <div className="section-title padded">
        <h2>Менеджеры</h2>
      </div>
      <div className="table-scroll">
        <table className="analytics-table">
          <thead>
            <tr>
              <th>Сотрудник</th>
              <th className="numeric">Обращения</th>
              <th className="numeric">Поступили</th>
              <th className="numeric">Отказы</th>
              <th className="numeric">Конверсия</th>
              <th className="numeric">Первое действие</th>
              <th className="numeric">Просрочено задач</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.name}</td>
                <td className="numeric">{number(row.created)}</td>
                <td className="numeric">{number(row.admitted)}</td>
                <td className="numeric">{number(row.refused)}</td>
                <td className="numeric">{percent(row.conversion)}</td>
                <td className="numeric">{minutes(row.response_minutes)}</td>
                <td className="numeric">{number(row.overdue_tasks)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

export function AnalyticsPage() {
  const { root } = useCompany();
  const { item, eyebrow } = useSection();
  const filters = useAnalyticsFilters();
  const { data, error, loading, reload } = useResource<Report>(
    `${root}/analytics?${filters.query}`,
  );
  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Аналитика"}
        description={
          data?.scope === "own"
            ? "Ваши обращения и поступления за период."
            : item?.description
        }
      />
      <AnalyticsFilters filters={filters} assignees={data?.assignees || []} />
      <ErrorAlert message={error} onRetry={reload} />
      {filters.pending || !data ? (
        (filters.pending || loading) && <LoadingState />
      ) : (
        <div className={`analytics ${loading ? "is-refreshing" : ""}`}>
          <Tiles totals={data.totals} />
          <p className="small muted">
            Если после отказа клиент поступил, он учтён в обоих показателях.
            Конверсия — доля новых обращений периода, которые привели к
            поступлению.
          </p>
          <Speed report={data} />
          <article className="card chart-card">
            <div className="section-title">
              <h2>Обращения и поступления</h2>
              <ul className="chart-legend">
                {SERIES.map((s) => (
                  <li key={s.key}>
                    <i style={{ background: s.color }} aria-hidden />
                    {s.label}
                  </li>
                ))}
              </ul>
            </div>
            <ColumnChart points={data.series} bucket={data.period.bucket} />
          </article>
          <div className="analytics-grid">
            <article className="card chart-card">
              <div className="section-title">
                <h2>Путь к поступлению</h2>
              </div>
              <p className="small muted">
                Сколько обращений периода дошли до этапа или дальше.
              </p>
              <Funnel steps={data.funnel} />
            </article>
            <article className="card chart-card">
              <div className="section-title">
                <h2>Почему отказываются</h2>
              </div>
              <BarList
                label="Причины отказов"
                color="var(--series-refused)"
                rows={data.refusal_reasons.map((r) => ({
                  key: r.reason,
                  label: r.reason,
                  value: r.count,
                }))}
                empty="Отказов за период нет."
              />
            </article>
          </div>
          <article className="card chart-card">
            <div className="section-title">
              <h2>Откуда приходят</h2>
            </div>
            <ConversionTable
              rows={data.sources}
              label="Источник"
              empty="Нет данных."
              withRefused
            />
          </article>
          <div className="analytics-grid">
            <article className="card chart-card">
              <div className="section-title">
                <h2>Реклама на сайте</h2>
              </div>
              <ConversionTable
                rows={data.campaigns}
                label="UTM-метки"
                empty="Заявок с сайта за период нет."
              />
            </article>
            <article className="card chart-card">
              <div className="section-title">
                <h2>С какой зависимостью</h2>
              </div>
              <ConversionTable
                rows={data.addictions}
                label="Зависимость"
                empty="Нет данных."
              />
            </article>
          </div>
          <Aftercare data={data.aftercare} />
          {data.team && <Team rows={data.team} />}
        </div>
      )}
    </>
  );
}
