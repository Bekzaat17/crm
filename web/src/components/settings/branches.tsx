"use client";
import { api } from "@/lib/api";
import type { Branch } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { useCompany } from "@/components/workspace/company-context";
import { DirectoryRow } from "./directory-row";

export function BranchSettings() {
  const { root, can, reload: reloadCompany } = useCompany();
  const manage = can("manage_branches");
  const branches = useResource<{ items: Branch[] }>(
    `${root}/branches${manage ? "?archived=1" : ""}`,
  );
  const refresh = () => {
    branches.reload();
    reloadCompany();
  };
  const create = useMutation(refresh);
  return (
    <article className="card">
      <div className="section-title">
        <h2>Филиалы</h2>
      </div>
      <p className="card-intro">
        Обращение относится к одному действующему филиалу. Филиал с обращениями
        не удаляется — его можно отправить в архив.
      </p>
      <ErrorAlert message={branches.error} onRetry={branches.reload} />
      {!branches.data ? (
        <LoadingState />
      ) : (
        branches.data.items.map((branch) =>
          manage ? (
            <DirectoryRow
              key={`${branch.id}-${branch.version}`}
              item={branch}
              path={`${root}/branches/${branch.id}`}
              label="Название филиала"
              maxLength={160}
              onSaved={refresh}
            />
          ) : (
            <div className="settings-row" key={branch.id}>
              <strong>{branch.name}</strong>
            </div>
          ),
        )
      )}
      {manage && (
        <form
          className="inline-form sales-section"
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const data = fields(form);
            void create.run(async () => {
              await api(`${root}/branches`, data);
              form.reset();
            });
          }}
        >
          <label className="sr-only" htmlFor="new-branch">
            Название нового филиала
          </label>
          <input
            id="new-branch"
            name="name"
            required
            maxLength={160}
            placeholder="Название нового филиала"
          />
          <button className="button primary" disabled={create.busy}>
            Добавить филиал
          </button>
        </form>
      )}
      <ErrorAlert message={create.error} />
    </article>
  );
}
