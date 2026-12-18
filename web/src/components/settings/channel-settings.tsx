"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { ChannelAccount } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";
import { WhatsAppPairing } from "./whatsapp-pairing";
import { ChannelTemplates } from "./channel-templates";

type Provider = ChannelAccount["provider"];

function ConnectForm({
  root,
  provider,
  onConnected,
}: {
  root: string;
  provider: Provider;
  onConnected: (account: ChannelAccount) => void;
}) {
  const { busy, error, run } = useMutation();
  return (
    <form
      className="auth-form channel-connect"
      onSubmit={(e) => {
        e.preventDefault();
        const data = fields(e.currentTarget);
        void run(async () =>
          onConnected(
            await api<ChannelAccount>(`${root}/channels`, {
              provider,
              ...data,
            }),
          ),
        );
      }}
    >
      <ErrorAlert message={error} />
      {provider === "telegram_bot" ? (
        <label>
          Токен бота от @BotFather
          <input name="token" required autoComplete="off" />
        </label>
      ) : provider === "instagram_login" ? (
        <>
          <p className="small muted">
            Нужен профессиональный аккаунт Instagram и приложение Meta с входом
            через Instagram (разрешение instagram_business_manage_messages).
          </p>
          <div className="form-grid">
            <label>
              Ключ доступа Instagram
              <input name="access_token" required autoComplete="off" />
            </label>
            <label>
              Секрет приложения (App secret)
              <input name="app_secret" required autoComplete="off" />
            </label>
          </div>
        </>
      ) : (
        <>
          <label>
            Phone number ID
            <input name="phone_number_id" required inputMode="numeric" />
          </label>
          <div className="form-grid">
            <label>
              Постоянный ключ доступа
              <input name="access_token" required autoComplete="off" />
            </label>
            <label>
              Секрет приложения (App secret)
              <input name="app_secret" required autoComplete="off" />
            </label>
          </div>
        </>
      )}
      <button className="button primary" disabled={busy}>
        Подключить
      </button>
    </form>
  );
}

function ChannelRow({
  root,
  account,
  templatesOpen,
  onToggleTemplates,
  onSaved,
}: {
  root: string;
  account: ChannelAccount;
  templatesOpen: boolean;
  onToggleTemplates: () => void;
  onSaved: () => void;
}) {
  const { busy, error, run } = useMutation(onSaved);
  const templated = account.supports_templates && account.is_active;
  return (
    <div
      className={`settings-row channel ${account.is_active ? "" : "archived"}`}
    >
      <strong>
        {account.provider_label}: {account.name}
      </strong>
      <span className="small muted">
        {account.last_event_at
          ? `Последнее сообщение ${formatDateTime(account.last_event_at)}`
          : "Сообщений ещё не было"}
        {account.last_error && ` · ошибка: ${account.last_error}`}
      </span>
      <div className="row-actions">
        {templated && (
          <button
            className="text-button"
            aria-expanded={templatesOpen}
            onClick={onToggleTemplates}
          >
            Шаблоны: {account.templates.length}
          </button>
        )}
        <button
          className="text-button"
          disabled={busy}
          onClick={() =>
            void run(() =>
              api(`${root}/channels/${account.id}`, {
                is_active: !account.is_active,
                version: account.version,
              }),
            )
          }
        >
          {account.is_active ? "Отключить" : "Включить"}
        </button>
      </div>
      <ErrorAlert message={error} />
      {templated && templatesOpen && (
        <ChannelTemplates root={root} account={account} onSaved={onSaved} />
      )}
    </div>
  );
}

/** Telegram, WhatsApp Business и Instagram Direct: клиенты пишут, менеджеры
 * отвечают из CRM. */
export function ChannelSettings({
  root,
  branches,
}: {
  root: string;
  branches: { id: string; name: string }[];
}) {
  const channels = useResource<{ items: ChannelAccount[] }>(`${root}/channels`);
  const [provider, setProvider] = useState<Provider | "">("");
  const [created, setCreated] = useState<ChannelAccount | null>(null);
  // Открытый редактор шаблонов не закрывается после сохранения.
  const [templatesOf, setTemplatesOf] = useState("");
  return (
    <article className="card sales-section">
      <div className="section-title">
        <h2>Мессенджеры</h2>
      </div>
      <p className="card-intro">
        Подключите рабочий номер WhatsApp, бота Telegram или Instagram Direct.
        Первое сообщение клиента создаёт заявку во «Входящих», а менеджер
        отвечает прямо из карточки. Ключи хранятся зашифрованными и больше не
        показываются.
      </p>
      <WhatsAppPairing
        key={root}
        root={root}
        branches={branches}
        accounts={
          channels.data?.items.filter((a) => a.provider === "waha") || []
        }
        reload={channels.reload}
      />
      <ErrorAlert message={channels.error} onRetry={channels.reload} />
      {!channels.data ? (
        <LoadingState />
      ) : (
        channels.data.items
          .filter((a) => a.provider !== "waha")
          .map((account) => (
            <ChannelRow
              key={`${account.id}-${account.version}`}
              root={root}
              account={account}
              templatesOpen={templatesOf === account.id}
              onToggleTemplates={() =>
                setTemplatesOf((open) =>
                  open === account.id ? "" : account.id,
                )
              }
              onSaved={channels.reload}
            />
          ))
      )}
      {created?.verify_token && (
        <div className="alert success channel-setup">
          <strong>Осталось настроить вебхук в кабинете Meta</strong>
          <span>
            Callback URL: <code>{created.webhook_url}</code>
          </span>
          <span>
            Verify token: <code>{created.verify_token}</code> — сохраните его
            сейчас, он показывается один раз.
          </span>
          <span>
            Подпишитесь на поле messages
            {created.provider === "instagram_login" && " у объекта Instagram"}.
          </span>
        </div>
      )}
      <div className="inline-form sales-section">
        <label className="sr-only" htmlFor="channel-provider">
          Канал
        </label>
        <select
          id="channel-provider"
          value={provider}
          onChange={(e) => setProvider(e.target.value as Provider | "")}
        >
          <option value="">Подключить мессенджер…</option>
          <option value="telegram_bot">Telegram-бот</option>
          <option value="whatsapp_cloud">WhatsApp Business (Cloud API)</option>
          <option value="instagram_login">Instagram Direct</option>
        </select>
      </div>
      {provider && (
        <ConnectForm
          key={provider}
          root={root}
          provider={provider}
          onConnected={(account) => {
            setCreated(account);
            setProvider("");
            channels.reload();
          }}
        />
      )}
    </article>
  );
}
