"use client";
import "./platform.css";
import { AIRouter } from "./ai-router";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Building2,
  LogOut,
  Plus,
  Settings2,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { useSession } from "@/lib/use-session";
import { Dialog } from "@/components/ui/dialog";
import { Brand } from "@/components/brand";
import { ErrorAlert, LoadingState, Notice } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { PageHeading } from "@/components/ui/page-heading";

type Company = {
  id: string;
  name: string;
  created_at: string;
  members: number;
  owner:
    | { state: "active"; email: string; name: string; pending_email?: string }
    | { state: "invited" | "expired"; email: string; expires_at: string }
    | { state: "missing" };
};

function OwnerCell({
  company,
  onInvite,
}: {
  company: Company;
  onInvite: () => void;
}) {
  const { owner } = company;
  if (owner.state === "active")
    return (
      <span>
        {owner.name} · {owner.email}
        {owner.pending_email && (
          <small className="pending-owner">
            Ожидает подтверждения · {owner.pending_email}
          </small>
        )}
      </span>
    );
  return (
    <span>
      {owner.state === "invited"
        ? `Приглашение: ${owner.email}`
        : owner.state === "expired"
          ? `Приглашение истекло: ${owner.email}`
          : "Владелец не назначен"}{" "}
      <button className="text-button" onClick={onInvite}>
        {owner.state === "missing" ? "Пригласить" : "Отправить снова"}
      </button>
    </span>
  );
}

function OwnerInviteDialog({
  company,
  onClose,
  onDone,
}: {
  company: Company;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const { busy, error, run } = useMutation();
  return (
    <Dialog title="Пригласить владельца" onClose={() => !busy && onClose()}>
      <p className="muted">
        Владелец компании «{company.name}» получит письмо со ссылкой на 7 дней.
        Прежнее приглашение владельца перестанет действовать.
      </p>
      <ErrorAlert message={error} />
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          const data = fields(e.currentTarget);
          void run(async () => {
            const result = await api<{ message: string }>(
              `platform/companies/${company.id}/owner-invitation`,
              data,
            );
            onDone(result.message);
          });
        }}
      >
        <label>
          Почта владельца
          <input
            name="owner_email"
            type="email"
            required
            maxLength={254}
            defaultValue={
              company.owner.state === "missing" ? "" : company.owner.email
            }
          />
        </label>
        <button className="button primary" disabled={busy}>
          Отправить приглашение
        </button>
      </form>
    </Dialog>
  );
}

function CompanySettings({
  company,
  onClose,
  onDone,
}: {
  company: Company;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [name, setName] = useState(company.name);
  const owner = company.owner;
  const pending = owner.state === "active" ? owner.pending_email : undefined;
  const current = owner.state === "missing" ? "" : owner.email;
  const original = pending ?? current;
  const [email, setEmail] = useState(original);
  const emailChanged = email.trim().toLowerCase() !== original.toLowerCase();
  const cancelling =
    !!pending && email.trim().toLowerCase() === current.toLowerCase();
  const [confirmation, setConfirmation] = useState("");
  const { busy, run, error, setError } = useMutation();
  return (
    <Dialog
      title={deleting ? "Удалить компанию?" : "Настройки компании"}
      onClose={() => !busy && onClose()}
    >
      <form
        className="auth-form company-editor"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            const result = await api<{ message: string }>(
              `platform/companies/${company.id}/${deleting ? "delete" : "rename"}`,
              deleting
                ? { confirmation }
                : {
                    previous_name: company.name,
                    name,
                    ...(emailChanged
                      ? { owner_email: email, previous_owner: owner }
                      : {}),
                  },
            );
            onDone(result.message);
          });
        }}
      >
        {deleting ? (
          <>
            <p className="alert">
              Компания «{company.name}», её настройки, приглашения и доступы
              сотрудников будут удалены без возможности восстановления. Учётные
              записи сотрудников сохранятся.
            </p>
            <label>
              Введите «{company.name}» для подтверждения
              <input
                key="confirm"
                autoComplete="off"
                required
                value={confirmation}
                onChange={(e) => setConfirmation(e.target.value)}
              />
            </label>
          </>
        ) : (
          <>
            <label>
              Название компании
              <input
                key="name"
                required
                maxLength={160}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              Почта владельца
              <input
                type="email"
                autoComplete="off"
                name="owner_email"
                maxLength={254}
                required={!!original}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Введите почту владельца"
              />
            </label>
            {owner.state === "active" ? (
              <div>
                <strong>Сейчас владелец · {current}</strong>
                {pending && !cancelling && (
                  <p>
                    Ожидает подтверждения · {pending}{" "}
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => setEmail(current)}
                    >
                      Отменить передачу
                    </button>
                  </p>
                )}
                <p className="muted">
                  {cancelling
                    ? "После сохранения ссылка станет недействительной. Владелец останется прежним."
                    : "На новый адрес придёт приглашение на 7 дней. После подтверждения новый аккаунт станет владельцем, а прежний сохранит доступ как администратор. Почта для входа в другие компании не изменится."}
                </p>
              </div>
            ) : (
              <p className="muted">
                При изменении адреса отправим новое приглашение. Прежняя ссылка
                перестанет действовать.
              </p>
            )}
          </>
        )}
        <ErrorAlert message={error} />
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={() => {
              if (!deleting) return onClose();
              setDeleting(false);
              setConfirmation("");
              setError("");
            }}
          >
            Отмена
          </button>
          <button
            className={deleting ? "button danger" : "button primary"}
            disabled={
              busy ||
              (deleting
                ? confirmation !== company.name
                : !name.trim() ||
                  (!emailChanged && name.trim() === company.name))
            }
          >
            {busy
              ? "Подождите…"
              : deleting
                ? "Удалить навсегда"
                : emailChanged && !cancelling
                  ? "Сохранить и пригласить"
                  : "Сохранить"}
          </button>
        </div>
        {!deleting && (
          <div className="company-remove">
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => {
                setDeleting(true);
                setError("");
              }}
            >
              <Trash2 size={16} />
              Удалить компанию
            </button>
            <p className="muted">
              Удаление недоступно, если есть клиенты, пополнения баланса или
              защищённые записи.
            </p>
          </div>
        )}
      </form>
    </Dialog>
  );
}

export function PlatformCompanies() {
  const router = useRouter();
  const session = useSession();
  const companies = useResource<{ items: Company[] }>(
    session.data?.user?.is_platform_admin ? "platform/companies" : null,
  );
  const create = useMutation(() => {
    companies.reload();
    session.reload();
  });
  const [editing, setEditing] = useState<Company | null>(null);
  const [routing, setRouting] = useState<Company | null>(null);
  const [notice, setNotice] = useState("");
  const [inviting, setInviting] = useState<Company | null>(null);

  if (session.error)
    return <ErrorAlert message={session.error} onRetry={session.reload} />;
  if (!session.data) return <LoadingState />;
  if (!session.data.user?.is_platform_admin)
    return (
      <main className="auth-shell">
        <div className="empty-state">
          <h2>Раздел платформы недоступен</h2>
          <p>Компании создаёт только администратор платформы.</p>
          <Link className="button secondary" href="/">
            Вернуться
          </Link>
        </div>
      </main>
    );
  const own = new Set(session.data.organizations.map((o) => o.id));
  return (
    <main className="platform-page">
      <header className="platform-header">
        <Brand />
        <button
          className="icon-button"
          aria-label="Выйти из аккаунта"
          onClick={() =>
            api("auth/logout", {}).finally(() => router.replace("/login"))
          }
        >
          <LogOut size={17} />
        </button>
      </header>
      <div className="workspace-content">
        <PageHeading
          eyebrow="АДМИНИСТРАТОР ПЛАТФОРМЫ"
          title="Компании"
          description="Управляйте компаниями, приглашениями владельцев и настройками ИИ. Данные компаний видны только их сотрудникам."
        />
        <Notice message={notice} onClose={() => setNotice("")} />
        <article className="card">
          <h3>Новая компания</h3>
          <ErrorAlert message={create.error} />
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const data = fields(form);
              void create.run(async () => {
                await api("platform/companies", data);
                form.reset();
                setNotice(
                  data.owner_email
                    ? "Компания создана, владельцу отправлено приглашение."
                    : "Компания создана, вы её владелец.",
                );
              });
            }}
          >
            <input
              name="name"
              required
              maxLength={160}
              placeholder="Название компании"
              aria-label="Название компании"
            />
            <input
              name="owner_email"
              type="email"
              maxLength={254}
              placeholder="Почта владельца (пусто — вы)"
              aria-label="Почта владельца"
            />
            <button className="button primary" disabled={create.busy}>
              <Plus size={16} /> Создать
            </button>
          </form>
        </article>
        <ErrorAlert message={companies.error} onRetry={companies.reload} />
        {!companies.data ? (
          <LoadingState />
        ) : (
          <div className="card table-card sales-section">
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Компания</th>
                    <th>Владелец</th>
                    <th>Сотрудники</th>
                    <th>Создана</th>
                    <th>Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {companies.data.items.map((company) => (
                    <tr key={company.id}>
                      <td>
                        <div className="member-cell">
                          <Building2 size={18} />
                          <strong>{company.name}</strong>
                        </div>
                      </td>
                      <td>
                        <OwnerCell
                          company={company}
                          onInvite={() => setInviting(company)}
                        />
                      </td>
                      <td data-label="Сотрудники">{company.members}</td>
                      <td data-label="Создана">
                        {formatDateTime(company.created_at)}
                      </td>
                      <td>
                        <div className="company-actions">
                          <button
                            className="text-button"
                            onClick={() => setEditing(company)}
                          >
                            <Settings2 size={16} />
                            Настройки
                          </button>
                          <button
                            className="text-button"
                            onClick={() => setRouting(company)}
                          >
                            <Sparkles size={16} />
                            Настройки ИИ
                          </button>
                          {own.has(company.id) && (
                            <Link
                              className="text-button"
                              href={`/c/${company.id}`}
                            >
                              Открыть <ArrowRight size={14} />
                            </Link>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
      {editing && (
        <CompanySettings
          company={editing}
          onClose={() => setEditing(null)}
          onDone={(message) => {
            setEditing(null);
            setNotice(message);
            companies.reload();
            session.reload();
          }}
        />
      )}
      {routing && (
        <AIRouter
          company={routing}
          onClose={() => setRouting(null)}
          onDone={() => {
            setNotice("Настройки ИИ сохранены · " + routing.name);
            setRouting(null);
          }}
        />
      )}
      {inviting && (
        <OwnerInviteDialog
          company={inviting}
          onClose={() => setInviting(null)}
          onDone={(message) => {
            setInviting(null);
            setNotice(message);
            companies.reload();
          }}
        />
      )}
    </main>
  );
}
