"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useInterval } from "@/lib/use-interval";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import type { WhatsAppTemplate } from "@/lib/types";
import { ErrorAlert } from "@/components/ui/feedback";
import { TemplateReply } from "./template-reply";

type ChatMessage = {
  id: string;
  direction: "in" | "out";
  author: string;
  sent_at: string | null;
  text: string;
  has_attachment: boolean;
  delivery: "" | "pending" | "sending" | "retry" | "sent" | "failed";
};

type Conversation = {
  id: string;
  source: string;
  source_label: string;
  title: string;
  channel: string;
  can_reply: boolean;
  window_open: boolean;
  templates: WhatsAppTemplate[];
  message_count: number;
  messages: ChatMessage[];
  imports: { created_at: string; created: number; note: string; by: string }[];
};

const DELIVERY: Record<string, string> = {
  pending: "Отправляется…",
  sending: "Отправляется…",
  retry: "Повтор отправки…",
  failed: "Не отправлено",
};

function Message({ message }: { message: ChatMessage }) {
  return (
    <div className={`chat-message chat-${message.direction}`}>
      <span className="small muted">
        {message.author ||
          (message.direction === "out" ? "Компания" : "Собеседник")}
        {message.sent_at && ` · ${formatDateTime(message.sent_at)}`}
      </span>
      <p>{message.text || (message.has_attachment ? "Вложение" : "")}</p>
      {message.has_attachment && message.text && (
        <span className="small muted">Есть вложение (не передано)</span>
      )}
      {DELIVERY[message.delivery] && (
        <span
          className={`small ${message.delivery === "failed" ? "danger-text" : "muted"}`}
        >
          {DELIVERY[message.delivery]}
        </span>
      )}
    </div>
  );
}

function ReplyBox({
  root,
  conversation,
  onSent,
}: {
  root: string;
  conversation: Conversation;
  onSent: () => void;
}) {
  const [text, setText] = useState("");
  const { busy, error, run } = useMutation(onSent);
  return (
    <form
      className="reply-box"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          await api(`${root}/conversations/${conversation.id}/reply`, { text });
          setText("");
        });
      }}
    >
      <ErrorAlert message={error} />
      <label className="sr-only" htmlFor={`reply-${conversation.id}`}>
        Ответ клиенту
      </label>
      <textarea
        id={`reply-${conversation.id}`}
        rows={2}
        maxLength={4000}
        required
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={`Ответ в ${conversation.source_label}`}
      />
      <button className="button primary" disabled={busy || !text.trim()}>
        Отправить
      </button>
    </form>
  );
}

/** Свободный ответ, пока окно открыто; потом — шаблон WhatsApp или подсказка. */
function Reply(props: {
  root: string;
  conversation: Conversation;
  onSent: () => void;
}) {
  const { root, conversation, onSent } = props;
  if (conversation.window_open) return <ReplyBox {...props} />;
  if (conversation.templates.length)
    return (
      <TemplateReply
        path={`${root}/conversations/${conversation.id}/reply`}
        templates={conversation.templates}
        onSent={onSent}
      />
    );
  return (
    <p className="small muted reply-closed">
      {conversation.source === "whatsapp"
        ? "Клиент писал больше суток назад: WhatsApp разрешает ответить только одобренным шаблоном. Добавьте шаблоны в «Настройки → Приём заявок → Мессенджеры» или позвоните клиенту."
        : "Клиент писал больше суток назад: ответить в этом канале можно только после его нового сообщения. Позвоните клиенту."}
    </p>
  );
}

/** Переписка обращения: каналы компании с ответом из CRM и импорт из браузера. */
export function LeadConversations({
  root,
  path,
  onReplied,
}: {
  root: string;
  path: string;
  onReplied: () => void;
}) {
  const { data, error, reload } = useResource<{ items: Conversation[] }>(path);
  const sending = data?.items.some((c) =>
    c.messages.some((m) =>
      ["pending", "sending", "retry"].includes(m.delivery),
    ),
  );
  // Новые сообщения клиента и статус отправки обновляются сами.
  useInterval(
    reload,
    data?.items.some((c) => c.can_reply) ? (sending ? 3000 : 20000) : null,
  );
  if (error) return <ErrorAlert message={error} />;
  if (!data?.items.length) return null;
  return (
    <article className="card sales-section">
      <h3>Переписка</h3>
      {data.items.map((conversation) => (
        <details key={conversation.id} className="conversation" open>
          <summary>
            {conversation.source_label} · {conversation.title} ·{" "}
            {conversation.message_count} сообщ.
          </summary>
          <p className="card-intro">
            {conversation.channel
              ? `Канал компании «${conversation.channel}»: отвечайте прямо отсюда.`
              : "Передано из браузера: CRM хранит только выбранные фрагменты, отвечайте в мессенджере."}
            {conversation.imports[0]?.note &&
              ` Последний импорт: ${conversation.imports[0].note}.`}
          </p>
          <div className="chat">
            {conversation.messages.map((m) => (
              <Message key={m.id} message={m} />
            ))}
          </div>
          {conversation.can_reply && (
            <Reply
              root={root}
              conversation={conversation}
              onSent={() => {
                reload();
                onReplied();
              }}
            />
          )}
        </details>
      ))}
    </article>
  );
}
