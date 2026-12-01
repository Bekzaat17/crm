import { number, percent } from "./format";
import type { FunnelStep } from "./types";

/** Как далеко дошли обращения периода: каждый этап — доля от всех обращений. */
export function Funnel({ steps }: { steps: FunnelStep[] }) {
  const total = steps[0]?.count || 0;
  if (!total)
    return <p className="chart-empty muted">Обращений за период нет.</p>;
  return (
    <ul className="bar-list funnel" aria-label="Путь к поступлению">
      {steps.map((step) => (
        <li key={step.stage}>
          <span className="bar-label" title={step.stage}>
            {step.stage}
          </span>
          <span className="bar-track">
            <span
              className="bar-fill"
              style={{
                width: `${(step.count / total) * 100}%`,
                background:
                  step.kind === "admitted"
                    ? "var(--series-admitted)"
                    : step.color || "var(--series-created)",
              }}
            />
          </span>
          <strong className="bar-value">
            {number(step.count)} · {percent(step.rate)}
          </strong>
        </li>
      ))}
    </ul>
  );
}
