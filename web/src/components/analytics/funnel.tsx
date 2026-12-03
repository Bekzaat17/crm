import { BarList } from "./bar-list";
import { number, percent } from "./format";
import type { FunnelStep } from "./types";

/** Как далеко дошли обращения периода: каждый этап — доля от всех обращений. */
export function Funnel({ steps }: { steps: FunnelStep[] }) {
  return (
    <BarList
      className="funnel"
      label="Путь к поступлению"
      color="var(--series-created)"
      empty="Обращений за период нет."
      rows={steps.map((step) => ({
        key: step.stage,
        label: step.stage,
        value: step.count,
        color:
          step.kind === "admitted"
            ? "var(--series-admitted)"
            : step.color || undefined,
        text: `${number(step.count)} · ${percent(step.rate)}`,
      }))}
    />
  );
}
