"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { PipelineMeta, Scenario, ScenarioRecipe } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { useCompany } from "@/components/workspace/company-context";
import { ScenarioCard } from "./scenario-card";

type Data = { items: Scenario[]; catalog: ScenarioRecipe[] };

/** Готовые сценарии рехаба: включить, настроить срок, добавить свои. */
export function ScenarioSettings() {
  const { root } = useCompany();
  const data = useResource<Data>(`${root}/scenarios`);
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const add = useMutation(data.reload);
  const [recipe, setRecipe] = useState("");
  if (data.error || meta.error)
    return (
      <ErrorAlert
        message={data.error || meta.error}
        onRetry={() => {
          data.reload();
          meta.reload();
        }}
      />
    );
  if (!data.data || !meta.data) return <LoadingState />;
  const { items, catalog } = data.data;
  const recipes = new Map(catalog.map((r) => [r.code, r]));
  // Неповторяемый сценарий добавляется один раз; повторяемые — сколько нужно.
  const available = catalog.filter(
    (r) => r.repeatable || !items.some((s) => s.recipe === r.code),
  );
  return (
    <article className="card">
      <div className="section-title">
        <h2>Сценарии</h2>
      </div>
      <p className="card-intro">
        CRM сама ставит задачи и напоминает о заявках, чтобы ни один родственник
        не остался без ответа. Включите нужные сценарии и выберите сроки.
        Уведомления приходят без данных клиента.
      </p>
      <div className="scenario-list">
        {items.map((scenario) => (
          <ScenarioCard
            key={`${scenario.id}-${scenario.version}`}
            root={root}
            scenario={scenario}
            recipe={recipes.get(scenario.recipe)}
            stages={meta.data!.stages}
            onSaved={data.reload}
          />
        ))}
      </div>
      {available.length > 0 && (
        <div className="inline-form sales-section">
          <label className="sr-only" htmlFor="new-scenario">
            Новый сценарий
          </label>
          <select
            id="new-scenario"
            value={recipe}
            onChange={(e) => setRecipe(e.target.value)}
          >
            <option value="">Добавить сценарий…</option>
            {available.map((r) => (
              <option key={r.code} value={r.code}>
                {r.title}
              </option>
            ))}
          </select>
          <button
            className="button primary"
            disabled={!recipe || add.busy}
            onClick={() =>
              void add.run(async () => {
                const stage = meta.data!.stages[0]?.id;
                await api(`${root}/scenarios`, {
                  recipe,
                  params: recipes
                    .get(recipe)
                    ?.params.some((p) => p.kind === "stage")
                    ? { stage }
                    : {},
                });
                setRecipe("");
              })
            }
          >
            Добавить
          </button>
        </div>
      )}
      <ErrorAlert message={add.error} />
    </article>
  );
}
