"use client";
import { Workflow } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import type { ScenarioRunRecord } from "@/lib/types";
import { useResource } from "@/lib/use-resource";

/** Что сделали сценарии по обращению: задачи и уведомления. */
export function LeadScenarioRuns({
  path,
  revision,
}: {
  path: string;
  /** Меняется при изменении обращения — журнал перечитывается. */
  revision: number;
}) {
  const runs = useResource<{ items: ScenarioRunRecord[] }>(
    `${path}?v=${revision}`,
  );
  if (!runs.data?.items.length) return null;
  return (
    <details className="card sales-section optional-panel">
      <summary>
        <Workflow size={16} aria-hidden /> Действия сценариев ·{" "}
        {runs.data.items.length}
      </summary>
      <div className="sales-history">
        {runs.data.items.map((run) => (
          <article key={run.id}>
            <strong>{run.title}</strong>
            <time>{formatDateTime(run.created_at)}</time>
            <p>{run.summary}</p>
          </article>
        ))}
      </div>
    </details>
  );
}
