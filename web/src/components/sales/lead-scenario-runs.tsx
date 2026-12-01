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
    <article className="card sales-section">
      <h3 className="icon-heading">
        <Workflow size={16} aria-hidden /> Сценарии
      </h3>
      <div className="sales-history">
        {runs.data.items.map((run) => (
          <article key={run.id}>
            <strong>{run.title}</strong>
            <time>{formatDateTime(run.created_at)}</time>
            <p>{run.summary}</p>
          </article>
        ))}
      </div>
    </article>
  );
}
