export type Bucket = "day" | "week" | "month";

export type Totals = {
  created: number;
  admitted: number;
  refused: number;
  conversion: number | null;
};

export type SeriesPoint = { start: string; created: number; admitted: number };

export type ConversionRow = {
  name: string;
  created: number;
  admitted: number;
  refused?: number;
  conversion: number | null;
};

export type FunnelStep = {
  stage: string;
  kind: "open" | "admitted";
  color: string;
  count: number;
  rate: number | null;
};

export type Report = {
  period: { from: string; to: string; bucket: Bucket };
  scope: "company" | "own";
  assignees: { id: string; name: string }[];
  totals: Totals;
  response: {
    responded: number;
    waiting: number;
    median_minutes: number | null;
    within_target: number | null;
    target_minutes: number;
  };
  time_to_admission: { median_days: number | null; admitted: number };
  series: SeriesPoint[];
  funnel: FunnelStep[];
  sources: ConversionRow[];
  campaigns: ConversionRow[];
  addictions: ConversionRow[];
  refusal_reasons: { reason: string; count: number }[];
  aftercare: {
    active: number;
    discharged: number;
    relapses: number;
    relapse_rate: number | null;
    readmitted: number;
    referrals: number;
  };
  team:
    | (Totals & {
        id: string;
        name: string;
        overdue_tasks: number;
        response_minutes: number | null;
      })[]
    | null;
};

/** Цвет закреплён за смыслом: обращения — синий, поступления — зелёный. */
export const SERIES = [
  { key: "created", label: "Обращения", color: "var(--series-created)" },
  { key: "admitted", label: "Поступили", color: "var(--series-admitted)" },
] as const;
