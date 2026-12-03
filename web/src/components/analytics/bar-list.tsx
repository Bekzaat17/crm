import { number } from "./format";

export type BarRow = {
  key: string;
  label: string;
  value: number;
  /** Свой цвет столбца; иначе общий color. */
  color?: string;
  /** Подпись вместо числа, например «12 · 40%». */
  text?: string;
};

/** Горизонтальные столбцы с подписями значений. */
export function BarList({
  rows,
  label,
  color,
  empty,
  className = "",
}: {
  rows: BarRow[];
  label: string;
  color: string;
  empty: string;
  className?: string;
}) {
  const max = Math.max(0, ...rows.map((row) => row.value));
  if (!max) return <p className="chart-empty muted">{empty}</p>;
  return (
    <ul className={`bar-list ${className}`.trim()} aria-label={label}>
      {rows.map((row) => (
        <li key={row.key}>
          <span className="bar-label" title={row.label}>
            {row.label}
          </span>
          <span className="bar-track">
            <span
              className="bar-fill"
              style={{
                width: `${(row.value / max) * 100}%`,
                background: row.color || color,
              }}
            />
          </span>
          <strong className="bar-value">{row.text ?? number(row.value)}</strong>
        </li>
      ))}
    </ul>
  );
}
