"use client";
import { api } from "@/lib/api";
import type { LeadSource } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { useCompany } from "@/components/workspace/company-context";
import { DirectoryRow } from "./directory-row";

export function LeadSourceSettings() {
  const { root } = useCompany();
  const sources = useResource<{ items: LeadSource[] }>(`${root}/sources`);
  const create = useMutation(sources.reload);
  return (
    <article className="card">
      <div className="section-title">
        <h2>Источники заявок</h2>
      </div>
      <p className="card-intro">
        Менеджер выбирает источник из этого списка, а отчёты показывают, откуда
        приходят поступления. Источник с обращениями не удаляется — его можно
        отправить в архив, статистика сохранится.
      </p>
      <ErrorAlert message={sources.error} onRetry={sources.reload} />
      {!sources.data ? (
        <LoadingState />
      ) : (
        sources.data.items.map((source) => (
          <DirectoryRow
            key={`${source.id}-${source.version}`}
            item={source}
            path={`${root}/sources/${source.id}`}
            label="Название источника"
            maxLength={120}
            onSaved={sources.reload}
          />
        ))
      )}
      <form
        className="inline-form sales-section"
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = fields(form);
          void create.run(async () => {
            await api(`${root}/sources`, data);
            form.reset();
          });
        }}
      >
        <label className="sr-only" htmlFor="new-source">
          Новый источник
        </label>
        <input
          id="new-source"
          name="name"
          required
          maxLength={120}
          placeholder="Например, реклама на радио"
        />
        <button className="button primary" disabled={create.busy}>
          Добавить источник
        </button>
      </form>
      <ErrorAlert message={create.error} />
    </article>
  );
}
