"use client";
import { LeadTags } from "@/components/sales/lead-tags";
import { PageControls } from "@/components/ui/page-controls";
import { formatDateTime } from "@/lib/format";
import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { ClientRecord, PipelineMeta } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";
import { ClientFields } from "./client-fields";
import { ContactFields, ContactRow } from "./contact-row";
import { NewLeadDialog } from "./new-lead-dialog";

export function ClientDetail() {
  const { clientId } = useParams<{ clientId: string }>();
  const { root, base, organization } = useCompany();
  const path = `${root}/clients/${clientId}`;
  const client = useResource<ClientRecord>(path);
  const [page, setPage] = useState(1);
  const history = useResource<ClientRecord>(
    page > 1 ? `${path}?page=${page}` : null,
  );
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const [creatingLead, setCreatingLead] = useState(false);
  const save = useMutation(client.reload);
  const addContact = useMutation(client.reload);
  if (client.error)
    return <ErrorAlert message={client.error} onRetry={client.reload} />;
  if (!client.data) return <LoadingState />;
  const record = client.data;
  const entry = page === 1 ? record : history.data;
  return (
    <>
      <PageHeading
        eyebrow={organization.name}
        title={record.name}
        description="Карточка клиента, контактные лица и обращения."
        actions={
          <>
            <Link
              className="button secondary"
              href={`${base}/clients${record.hidden ? "?hidden=1" : ""}`}
            >
              <ArrowLeft size={16} /> К списку
            </Link>
            <button
              className="button primary"
              disabled={!meta.data}
              onClick={() => setCreatingLead(true)}
            >
              <Plus size={16} /> Новое обращение
            </button>
          </>
        }
      />
      <div className="detail-grid">
        <article className="card">
          <h3>Данные клиента</h3>
          <ErrorAlert message={meta.error} onRetry={meta.reload} />
          <ErrorAlert message={save.error} />
          <form
            key={record.version}
            className="auth-form"
            onSubmit={(e) => {
              e.preventDefault();
              const data = fields(e.currentTarget);
              void save.run(() =>
                api(path, { ...data, version: record.version }),
              );
            }}
          >
            <ClientFields client={record} />
            <button className="button primary" disabled={save.busy}>
              Сохранить карточку
            </button>
          </form>
          <button
            className="text-button sales-section"
            disabled={save.busy}
            onClick={() => {
              if (
                record.hidden ||
                window.confirm(
                  "Убрать клиента только из вашего списка? Обращения, задачи и поиск сохранятся. Вернуть карточку можно через «Скрытые мной».",
                )
              )
                void save.run(() =>
                  api(path, {
                    version: record.version,
                    hidden: !record.hidden,
                  }),
                );
            }}
          >
            {record.hidden ? "Вернуть в мой список" : "Убрать из моего списка"}
          </button>
        </article>
        <div>
          <article className="card">
            <h3>Родственники и контактные лица</h3>
            {record.contacts?.map((contact) => (
              <ContactRow
                key={`${contact.id}-${contact.version}`}
                path={`${path}/contacts/${contact.id}`}
                contact={contact}
                onChanged={client.reload}
              />
            ))}
            <h4 className="sales-section">Новый контакт</h4>
            <ErrorAlert message={addContact.error} />
            <form
              className="auth-form related-form"
              onSubmit={(e) => {
                e.preventDefault();
                const form = e.currentTarget;
                const data = fields(form);
                void addContact.run(async () => {
                  await api(`${path}/contacts`, data);
                  form.reset();
                });
              }}
            >
              <ContactFields />
              <button className="button secondary" disabled={addContact.busy}>
                Добавить контакт
              </button>
            </form>
          </article>
          <article className="card sales-section">
            <h3>Обращения клиента</h3>
            <ErrorAlert message={history.error} onRetry={history.reload} />
            {page > 1 && history.loading ? (
              <LoadingState />
            ) : entry?.leads?.length ? (
              entry?.leads?.map((lead) => (
                <Link
                  className="client-lead"
                  key={lead.id}
                  href={`${base}/leads/${lead.id}`}
                >
                  <strong>{lead.title}</strong>
                  <LeadTags lead={lead} />
                  <span>
                    {lead.stage_label} · {formatDateTime(lead.created_at)}
                  </span>
                </Link>
              ))
            ) : (
              <p className="small muted">Обращений пока нет.</p>
            )}
            <PageControls
              page={page}
              onPage={setPage}
              total={record.leads_total || 0}
              more={!!entry?.leads_more}
            />
          </article>
        </div>
      </div>
      {creatingLead && meta.data && (
        <NewLeadDialog
          meta={meta.data}
          client={record}
          onClose={() => setCreatingLead(false)}
        />
      )}
    </>
  );
}
