import { number, percent } from "./format";
import type { ConversionRow } from "./types";

/** Таблица «откуда → сколько поступили»: источники, кампании, зависимости. */
export function ConversionTable({
  rows,
  label,
  empty,
  withRefused = false,
}: {
  rows: ConversionRow[];
  label: string;
  empty: string;
  withRefused?: boolean;
}) {
  if (!rows.length) return <p className="chart-empty muted">{empty}</p>;
  return (
    <div className="table-scroll">
      <table className="analytics-table">
        <thead>
          <tr>
            <th>{label}</th>
            <th className="numeric">Обращения</th>
            <th className="numeric">Поступили</th>
            {withRefused && <th className="numeric">Отказы</th>}
            <th className="numeric">Конверсия</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name}>
              <td>{row.name}</td>
              <td className="numeric">{number(row.created)}</td>
              <td className="numeric">{number(row.admitted)}</td>
              {withRefused && (
                <td className="numeric">{number(row.refused ?? 0)}</td>
              )}
              <td className="numeric">{percent(row.conversion)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
