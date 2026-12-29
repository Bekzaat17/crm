"use client";
import { LeadTags } from "@/components/sales/lead-tags";
import { useInterval } from "@/lib/use-interval";
import { useState } from "react";
import Link from "next/link";
import { Plus, Search, Settings2 } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import type { LeadRecord, PipelineMeta, Stage } from "@/lib/types";
import { useRouter, useSearchParams } from "next/navigation";
import { PageControls, usePageNumber } from "@/components/ui/page-controls";
import { Segmented } from "@/components/ui/segmented";
import { formatDateTime } from "@/lib/format";
import type { Page } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { updateFilters, useUrlQuery } from "@/lib/use-url-query";
import { ErrorAlert, LoadingState, Notice } from "@/components/ui/feedback";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { useSection } from "@/components/workspace/shell";
import { LeadCard } from "./lead-card";
import { NewLeadDialog } from "./new-lead-dialog";
import { RefusalDialog } from "./refusal-dialog";

type PendingMove = { lead: LeadRecord; stage: Stage };

export function LeadsBoard() {
  const router = useRouter();
  const { root, base } = useCompany();
  const { item, eyebrow } = useSection();
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const search = useUrlQuery("q");
  const params = useSearchParams();
  const page = usePageNumber();
  const scope =
    ["archive", "waiting", "deferred"].find(
      (key) => key === params.get("scope"),
    ) || "open";
  const archive = scope === "archive";
  const branch = scope === "waiting" ? params.get("branch") || "" : "";

  const unplanned = scope === "open" && params.get("unplanned") === "1";
  const mine = params.get("mine") === "1";
  const stages = (meta.data?.stages || []).filter(
    (stage) => (stage.kind !== "open") === archive,
  );
  const stage = stages.find((stage) => stage.id === params.get("stage"));
  const board = scope === "open" && !stage;
  const query = new URLSearchParams({
    q: search.value,
    scope,
    branch,
    stage: stage?.id || "",
    mine: mine ? "1" : "",
    unplanned: unplanned ? "1" : "",
    board: board ? "1" : "",
    page: String(page),
  });
  const list = useResource<Page<LeadRecord>>(
    meta.data ? `${root}/leads?${query}` : null,
  );
  const [notice, setNotice] = useState("");
  const [creating, setCreating] = useState(false);
  const [refusal, setRefusal] = useState<PendingMove | null>(null);
  const [moving, setMoving] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const [moveError, setMoveError] = useState("");
  useInterval(
    list.reload,
    moving || refusal || creating || page > 1 || archive ? null : 60000,
  );
  async function move(lead: LeadRecord, stage: Stage, reason?: string) {
    setMoveError("");
    setMoving(lead.id);
    try {
      await api<LeadRecord>(`${root}/leads/${lead.id}`, {
        stage: stage.id,
        version: lead.version,
        ...(reason ? { refusal_reason: reason } : {}),
      });
      if (stage.kind === "admitted") {
        router.push(`${base}/leads/${lead.id}#admission`);
        return;
      }
      setNotice(
        stage.kind === "open"
          ? `Этап изменён на «${stage.name}».`
          : `«${stage.name}» · Обращение перенесено в архив.`,
      );
      list.reload();
    } catch (cause) {
      setMoveError(errorMessage(cause));
    } finally {
      setMoving(null);
    }
  }

  function drop(stage: Stage, leadId: string) {
    setDropTarget(null);
    const lead = list.data?.items.find((l) => l.id === leadId);
    if (!lead || lead.stage === stage.id || moving) return;
    if (stage.kind === "refused") setRefusal({ lead, stage });
    else void move(lead, stage);
  }

  return (
    <>
      <PageHeading
        eyebrow={eyebrow}
        title={item?.label || "Воронка"}
        description={
          archive
            ? "Поступления и отказы. Чтобы вернуть обращение в работу, откройте его и измените этап."
            : unplanned
              ? "Открытые обращения без запланированного контакта и без открытых задач."
              : undefined
        }
        actions={
          <>
            {meta.data?.can_manage_pipeline && (
              <Link
                className="button secondary"
                href={`${base}/settings/pipeline`}
              >
                <Settings2 size={16} /> Этапы
              </Link>
            )}
            <button
              className="button primary"
              disabled={!meta.data}
              onClick={() => setCreating(true)}
            >
              <Plus size={16} /> Новое обращение
            </button>
          </>
        }
      />
      <section className="sales-workspace">
        <div className="sales-toolbar">
          <Segmented
            label="Раздел воронки"
            value={scope}
            options={[
              { value: "open", label: "В работе" },
              { value: "waiting", label: "Ожидание места" },
              { value: "deferred", label: "Отложенные" },
              { value: "archive", label: "Архив" },
            ]}
            onChange={(value) => {
              setNotice("");
              updateFilters({
                scope: value === "open" ? "" : value,
                branch: "",
                stage: "",
                unplanned: "",
              });
            }}
          />
          {scope === "open" && (
            <label
              className="mine-filter"
              title="Нет даты следующего контакта и открытых задач"
            >
              <input
                type="checkbox"
                checked={unplanned}
                onChange={(e) =>
                  updateFilters({ unplanned: e.target.checked ? "1" : "" })
                }
              />
              Без следующего шага
            </label>
          )}
          {meta.data?.can_assign && (
            <label className="mine-filter">
              <input
                type="checkbox"
                checked={mine}
                onChange={(e) =>
                  updateFilters({ mine: e.target.checked ? "1" : "" })
                }
              />
              Только мои
            </label>
          )}
          <form className="sales-search" onSubmit={(e) => e.preventDefault()}>
            <Search size={17} />
            <label className="sr-only" htmlFor="lead-search">
              Поиск обращений
            </label>
            <input
              id="lead-search"
              placeholder="Имя, телефон или название"
              value={search.draft}
              onChange={(e) => search.setDraft(e.target.value)}
            />
          </form>
          <select
            aria-label="Фильтр по этапу"
            value={stage?.id || ""}
            onChange={(e) => updateFilters({ stage: e.target.value })}
          >
            <option value="">Все этапы</option>
            {stages.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          {scope === "waiting" && (
            <select
              aria-label="Где ждут место"
              value={branch}
              onChange={(e) => updateFilters({ branch: e.target.value })}
            >
              <option value="">Все филиалы</option>
              {meta.data?.branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}
          <span className="muted small">Всего: {list.data?.total ?? "…"}</span>
        </div>
        <ErrorAlert
          message={meta.error || list.error}
          onRetry={() => {
            if (meta.error) meta.reload();
            if (list.error) list.reload();
          }}
        />
        <ErrorAlert message={moveError} onRetry={list.reload} />
        <Notice message={notice} onClose={() => setNotice("")} />
        {list.error || meta.error ? null : !list.data || !meta.data ? (
          <LoadingState />
        ) : !board ? (
          <>
            <div className="card lead-results">
              {!list.data.items.length && (
                <p className="muted">
                  Обращений нет. Проверьте поиск и выбранные фильтры.
                </p>
              )}
              {list.data.items.map((lead) => (
                <Link
                  key={lead.id}
                  className="client-lead"
                  href={`${base}/leads/${lead.id}`}
                >
                  <strong>
                    {lead.client_name} · {lead.title}
                    <LeadTags lead={lead} />
                  </strong>
                  <span>
                    {lead.stage_label} · {lead.assignee_name} ·{" "}
                    {scope === "deferred"
                      ? `Вернуть ${formatDateTime(lead.deferred_until)}`
                      : scope === "waiting"
                        ? `${lead.waiting_branch_name} · ${lead.next_contact_at ? "Связаться " + formatDateTime(lead.next_contact_at) : "Контакт не назначен"}`
                        : "Обновлено " + formatDateTime(lead.updated_at)}
                  </span>
                </Link>
              ))}
            </div>
            <PageControls
              page={page}
              more={list.data.has_more}
              total={list.data.total}
            />
          </>
        ) : (
          <div className="pipeline-board">
            {stages.map((stage) => {
              const count = list.data?.counts?.[stage.id] || 0;
              const leads = list.data!.items.filter(
                (l) => l.stage === stage.id,
              );
              return (
                <section
                  key={stage.id}
                  className={`pipeline-lane lane-${stage.kind} ${dropTarget === stage.id ? "lane-drop" : ""}`}
                  style={
                    stage.color ? { borderTopColor: stage.color } : undefined
                  }
                  aria-label={stage.name}
                  onDragOver={(e) => {
                    e.preventDefault();
                    e.dataTransfer.dropEffect = "move";
                    setDropTarget(stage.id);
                  }}
                  onDragLeave={() => setDropTarget(null)}
                  onDrop={(e) => {
                    e.preventDefault();
                    drop(stage, e.dataTransfer.getData("text/lead-id"));
                  }}
                >
                  <header>
                    <strong>{stage.name}</strong>
                    {count > leads.length ? (
                      <button
                        className="text-button"
                        aria-label={`Показать все обращения на этапе ${stage.name}: ${count}`}
                        onClick={() => updateFilters({ stage: stage.id })}
                      >
                        {count} →
                      </button>
                    ) : (
                      <span>{count}</span>
                    )}
                  </header>
                  <div>
                    {leads.map((lead) => (
                      <LeadCard
                        key={lead.id}
                        lead={lead}
                        href={`${base}/leads/${lead.id}`}
                        pending={moving === lead.id}
                        stages={meta.data!.stages}
                        disabled={!!moving}
                        onMove={(target) => drop(target, lead.id)}
                      />
                    ))}
                    {count > leads.length && (
                      <button
                        className="button secondary full"
                        onClick={() => updateFilters({ stage: stage.id })}
                      >
                        Показать все ({count})
                      </button>
                    )}
                    {!leads.length && (
                      <p className="lane-empty">Нет обращений</p>
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </section>
      {creating && meta.data && (
        <NewLeadDialog meta={meta.data} onClose={() => setCreating(false)} />
      )}
      {refusal && (
        <RefusalDialog
          stageName={refusal.stage.name}
          onClose={() => setRefusal(null)}
          onConfirm={(reason) => {
            setRefusal(null);
            void move(refusal.lead, refusal.stage, reason);
          }}
        />
      )}
    </>
  );
}
