"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { DistributionRule, PipelineMeta } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert, LoadingState, Notice } from "@/components/ui/feedback";

type Props = {
  root: string;
  staff: PipelineMeta["assignees"];
  branches: PipelineMeta["branches"];
  onSaved: () => void;
};

function RuleForm({
  root,
  rule,
  staff,
  branches,
  onSaved,
}: Props & { rule: DistributionRule }) {
  const branchName = new Map(branches.map((b) => [b.id, b.name]));
  const [mode, setMode] = useState(rule.mode);
  const [chosen, setChosen] = useState(new Set(rule.participants));
  const [saved, setSaved] = useState("");
  const { busy, error, run } = useMutation();
  const toggle = (id: string) =>
    setChosen((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <form
      className="auth-form"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          await api(`${root}/distribution`, {
            mode,
            participants: [...chosen],
            version: rule.version,
          });
          setSaved("Правило распределения сохранено.");
          onSaved();
        });
      }}
    >
      <ErrorAlert message={error} />
      <Notice message={saved} onClose={() => setSaved("")} />
      <label>
        Кому отдавать новые заявки
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value as DistributionRule["mode"])}
        >
          {rule.modes.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>
      </label>
      {mode !== "manual" && (
        <fieldset className="check-list">
          <legend>Кто принимает заявки</legend>
          {staff.map((member) => (
            <label key={member.id} className="confirmation-check">
              <input
                type="checkbox"
                checked={chosen.has(member.id)}
                onChange={() => toggle(member.id)}
              />
              {member.name}
              {branches.length > 1 && (
                <span className="muted">
                  {" "}
                  ·{" "}
                  {(member.branch_id && branchName.get(member.branch_id)) ||
                    "все филиалы"}
                </span>
              )}
            </label>
          ))}
        </fieldset>
      )}
      {mode !== "manual" && branches.length > 1 && (
        <p className="small muted">
          Заявку филиала получают его сотрудники и те, у кого филиал не указан.
          Если таких нет среди выбранных — все выбранные. Филиал сотрудника
          задаётся в разделе «Команда».
        </p>
      )}
      <button className="button primary" disabled={busy}>
        Сохранить
      </button>
    </form>
  );
}

/** Распределение заявок с сайта и звонков между менеджерами. */
export function DistributionSettings({
  rule,
  ...props
}: Props & { rule: DistributionRule | null }) {
  return (
    <article className="card">
      <div className="section-title">
        <h2>Распределение заявок</h2>
      </div>
      <p className="card-intro">
        Заявки с сайта и звонки с выбором «По правилам компании» получают
        сотрудники по очереди или тот, у кого меньше открытых обращений.
        Отключённые сотрудники пропускаются автоматически.
      </p>
      {rule ? (
        <RuleForm key={rule.version} rule={rule} {...props} />
      ) : (
        <LoadingState />
      )}
    </article>
  );
}
