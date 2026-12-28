"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { HeartHandshake } from "lucide-react";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, todayInput } from "@/lib/format";
import type {
  AftercareCase,
  AftercareCheckin,
  CheckinOutcome,
  LeadRecord,
} from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert } from "@/components/ui/feedback";
import {
  OutcomeButtons,
  type OutcomeOption,
} from "@/components/ui/outcome-buttons";
import { useCompany } from "@/components/workspace/company-context";

const OUTCOMES: OutcomeOption<CheckinOutcome>[] = [
  { value: "stable", label: "Стабилен", primary: true },
  { value: "struggling", label: "Трудности" },
  { value: "no_contact", label: "Не дозвонились" },
  {
    value: "relapse",
    label: "Срыв",
    confirm: "Отметить срыв? CRM откроет обращение «Повторное поступление».",
  },
];

type Response = { case: AftercareCase | null };

function Discharge({ path, onDone }: { path: string; onDone: () => void }) {
  const { busy, error, run } = useMutation(onDone);
  const [day, setDay] = useState(todayInput());
  return (
    <form
      className="inline-form"
      onSubmit={(e) => {
        e.preventDefault();
        void run(() => api(`${path}/discharge`, { discharged_on: day }));
      }}
    >
      <ErrorAlert message={error} />
      <label className="sr-only" htmlFor="discharged-on">
        Дата выписки
      </label>
      <input
        id="discharged-on"
        type="date"
        required
        max={todayInput()}
        value={day}
        onChange={(e) => setDay(e.target.value)}
      />
      <button className="button primary" disabled={busy}>
        Отметить выписку
      </button>
    </form>
  );
}

function Checkin({
  checkin,
  root,
  actionable,
  onDone,
}: {
  checkin: AftercareCheckin;
  root: string;
  /** Итог отмечается только у ближайшего контакта, остальные — в плане. */
  actionable: boolean;
  onDone: () => void;
}) {
  const { busy, error, run } = useMutation(onDone);
  const [note, setNote] = useState("");
  const today = todayInput();
  const overdue = checkin.due_on < today;
  const early = checkin.due_on > today;
  if (checkin.completed_at)
    return (
      <li className="checkin done">
        <span>
          {checkin.label} · {formatDate(checkin.due_on)}
        </span>
        <strong>{checkin.outcome_label}</strong>
        <span className="small muted">
          Отмечено {formatDateTime(checkin.completed_at)}
        </span>
        {checkin.note && <span className="small muted">{checkin.note}</span>}
      </li>
    );
  if (!actionable)
    return (
      <li className="checkin planned">
        <span>
          {checkin.label} · {formatDate(checkin.due_on)}
        </span>
        <span className="small muted">Запланирован</span>
      </li>
    );
  return (
    <li className={`checkin ${overdue ? "overdue" : ""}`}>
      <span>
        {checkin.label} · {formatDate(checkin.due_on)}
        {overdue && " · просрочен"}
        {early && " · ещё не наступил"}
      </span>
      <ErrorAlert message={error} />
      <input
        value={note}
        maxLength={1000}
        onChange={(e) => setNote(e.target.value)}
        placeholder="Как дела у выпускника"
        aria-label={`Комментарий: ${checkin.label}`}
      />
      <OutcomeButtons
        label="Итог контакта"
        options={
          early
            ? OUTCOMES.map((option) => ({
                ...option,
                confirm: `Звонок запланирован на ${formatDate(checkin.due_on)}\n\n${option.confirm ?? "Записать результат «" + option.label + "» сегодня и закрыть звонок досрочно?"}`,
              }))
            : OUTCOMES
        }
        disabled={busy}
        onPick={(outcome) =>
          void run(() =>
            api(`${root}/aftercare/checkins/${checkin.id}`, { outcome, note }),
          )
        }
      />
    </li>
  );
}

/** Выписка и сопровождение выпускника по обращению с поступлением. */
export function LeadAftercare({
  lead,
  onChanged,
}: {
  lead: LeadRecord;
  onChanged: () => void;
}) {
  const { root, base } = useCompany();
  const path = `${root}/leads/${lead.id}/aftercare`;
  const data = useResource<Response>(path);
  const close = useMutation(() => {
    data.reload();
    onChanged();
  });
  const refresh = () => {
    data.reload();
    onChanged();
  };
  const current = data.data?.case;
  const caseId = current?.id;
  useEffect(() => {
    if (caseId && window.location.hash === "#aftercare")
      document.getElementById("aftercare")?.scrollIntoView();
  }, [caseId]);
  if (!current && lead.stage_kind !== "admitted") return null;
  return (
    <article id="aftercare" className="card sales-section">
      <h3 className="icon-heading">
        <HeartHandshake size={16} aria-hidden /> Сопровождение после выписки
      </h3>
      <ErrorAlert message={data.error || close.error} onRetry={data.reload} />
      {!data.data ? null : !current ? (
        <>
          <p className="card-intro">
            Отметьте выписку — CRM поставит звонки выпускнику через неделю,
            месяц, 3, 6 и 12 месяцев.
          </p>
          <Discharge path={path} onDone={refresh} />
        </>
      ) : (
        <>
          <p className="card-intro">
            Выписан {formatDate(current.discharged_on)} ·{" "}
            <strong>{current.status_label}</strong>
            {current.readmission_id && (
              <>
                {" · "}
                <Link href={`${base}/leads/${current.readmission_id}`}>
                  Повторное поступление
                </Link>
              </>
            )}
          </p>
          <ol className="checkins">
            {current.checkins?.map((checkin) => (
              <Checkin
                key={`${checkin.id}-${checkin.completed_at}`}
                checkin={checkin}
                root={root}
                actionable={checkin.id === current.next_checkin?.id}
                onDone={refresh}
              />
            ))}
          </ol>
          {current.status === "active" && (
            <div className="task-actions">
              {(
                [
                  ["completed", "Завершить сопровождение"],
                  ["lost", "Связь потеряна"],
                ] as const
              ).map(([status, label]) => (
                <button
                  key={status}
                  className="button secondary"
                  disabled={close.busy}
                  onClick={() =>
                    void close.run(() =>
                      api(`${root}/aftercare/${current.id}/close`, {
                        status,
                        version: current.version,
                      }),
                    )
                  }
                >
                  {label}
                </button>
              ))}
            </div>
          )}
        </>
      )}
    </article>
  );
}
