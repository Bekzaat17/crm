"use client";
import { api } from "@/lib/api";
import type {
  PipelineMeta,
  Scenario,
  ScenarioParam,
  ScenarioRecipe,
} from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";

/** Поле параметра рецепта: длительность, этап, вид задачи или текст. */
function ParamField({
  param,
  value,
  stages,
}: {
  param: ScenarioParam;
  value: string | number | undefined;
  stages: PipelineMeta["stages"];
}) {
  const options =
    param.kind === "stage"
      ? stages.map((s) => ({ value: s.id, label: s.name }))
      : param.choices;
  return (
    <label>
      {param.label}
      {options ? (
        <select
          name={param.name}
          defaultValue={value === undefined ? "" : String(value)}
        >
          {param.kind === "stage" && <option value="">Выберите этап</option>}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          name={param.name}
          maxLength={240}
          defaultValue={value ?? ""}
          placeholder={
            param.kind === "text" ? "По умолчанию по виду задачи" : ""
          }
        />
      )}
    </label>
  );
}

/** Значения формы в типах параметров: длительность — число минут. */
function paramValues(recipe: ScenarioRecipe, form: HTMLFormElement) {
  const data = fields(form);
  return Object.fromEntries(
    recipe.params.map((p) => [
      p.name,
      p.kind === "duration" ? Number(data[p.name]) : String(data[p.name] ?? ""),
    ]),
  );
}

export function ScenarioCard({
  root,
  scenario,
  recipe,
  stages,
  onSaved,
}: {
  root: string;
  scenario: Scenario;
  recipe: ScenarioRecipe | undefined;
  stages: PipelineMeta["stages"];
  onSaved: () => void;
}) {
  const { busy, error, run } = useMutation(onSaved);
  const path = `${root}/scenarios/${scenario.id}`;
  const save = (data: Record<string, unknown>) =>
    run(() => api(path, { ...data, version: scenario.version }));
  return (
    <article className={`scenario ${scenario.enabled ? "" : "archived"}`}>
      <header>
        <label className="switch">
          <input
            type="checkbox"
            checked={scenario.enabled}
            aria-label={`Сценарий «${scenario.title}» включён`}
            disabled={busy}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <strong>{scenario.title}</strong>
        </label>
        {recipe?.repeatable && (
          <button
            className="text-button danger-text"
            disabled={busy}
            onClick={() =>
              window.confirm("Удалить сценарий? Журнал запусков сохранится.") &&
              void run(() => api(`${path}/delete`, {}))
            }
          >
            Удалить
          </button>
        )}
      </header>
      <p className="small muted">{scenario.description}</p>
      {scenario.problem && (
        <p className="small danger-text">{scenario.problem}</p>
      )}
      <ErrorAlert message={error} />
      {recipe && recipe.params.length > 0 && (
        <form
          className="scenario-params"
          onSubmit={(e) => {
            e.preventDefault();
            void save({ params: paramValues(recipe, e.currentTarget) });
          }}
        >
          {recipe.params.map((param) => (
            <ParamField
              key={param.name}
              param={param}
              value={scenario.params[param.name]}
              stages={stages}
            />
          ))}
          <button className="button secondary" disabled={busy}>
            Сохранить
          </button>
        </form>
      )}
    </article>
  );
}
