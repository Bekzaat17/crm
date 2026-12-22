"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useInterval } from "@/lib/use-interval";
import { useMutation } from "@/lib/use-mutation";
import { useResource } from "@/lib/use-resource";
import type { AssistantInfo, ReplyTemplate } from "@/lib/types";
import { ErrorAlert } from "@/components/ui/feedback";
import { TemplateReply } from "./template-reply";

type ChatMessage = {
  id: string;
  direction: "in" | "out";
  author: string;
  sent_at: string | null;
  text: string;
  has_attachment: boolean;
  delivery:
    "" | "pending" | "sending" | "retry" | "sent" | "failed" | "unknown";
};

type Conversation = {
  id: string;
  source_label: string;
  title: string;
  channel: string;
  waha: boolean;
  can_reply: boolean;
  window_open: boolean;
  closed_hint: string;
  templates: ReplyTemplate[];
  message_count: number;
  messages: ChatMessage[];
  imports: { created_at: string; created: number; note: string; by: string }[];
};

const DELIVERY: Record<string, string> = {
  pending: "Отправляется…",
  sending: "Отправляется…",
  retry: "Повтор отправки…",
  unknown: "Проверьте отправку на телефоне",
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

function Draft({
  path,
  price,
  insert,
}: {
  path: string;
  price: number;
  insert: (text: string) => void;
}) {
  const [id, setId] = useState("");
  const start = useMutation();
  const result = useResource<{
    status: string;
    text: string;
    sources?: string[];
    search_mode?: string;
    reason?: string;
  }>(id ? path + "?run=" + id : null);
  const pending =
    !!id &&
    !result.error &&
    !["done", "failed"].includes(result.data?.status ?? "");
  useInterval(result.reload, pending && !result.loading ? 2500 : null);
  return (
    <div>
      <button
        type="button"
        className="text-button"
        disabled={pending || start.busy}
        onClick={() =>
          void start.run(async () => {
            const r = await api<{ id: string }>(path, {
              operation: crypto.randomUUID(),
              credits: price,
            });
            setId(r.id);
          })
        }
      >
        {pending ? "Готовим черновик…" : "Черновик ИИ · до " + price + " кр."}
      </button>
      <ErrorAlert message={start.error || result.error} />
      {pending && result.data?.reason === "reconciliation" && (
        <p>Ждём сверку расходов. Повторять запрос не нужно.</p>
      )}
      {result.data?.search_mode === "fallback" && (
        <p className="small muted">
          Справка подобрана по словам. Проверьте условия.
        </p>
      )}
      {!result.error &&
        !start.error &&
        result.data?.status === "done" &&
        (result.data.text ? (
          <>
            <p>{result.data.text}</p>
            {result.data.sources?.length ? (
              <p className="small muted">
                Материалы центра · {result.data.sources.join(", ")}
              </p>
            ) : null}
            <button
              className="text-button"
              type="button"
              disabled={start.busy}
              onClick={() =>
                void start.run(async () => {
                  const fresh = await api<{ status: string; text: string }>(
                    path + "?run=" + id,
                  );
                  if (
                    fresh.status !== "done" ||
                    fresh.text !== result.data?.text
                  )
                    throw new Error("Черновик изменился. Обновите чат.");
                  insert(fresh.text);
                  setId("");
                })
              }
            >
              Вставить и проверить
            </button>
          </>
        ) : (
          <p>Ответьте лично. ИИ не предложил безопасный ответ.</p>
        ))}
      {result.data?.status === "failed" && (
        <p>Черновик не готов. Проверьте расходы и лимиты.</p>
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
  const info = useResource<AssistantInfo>(
    conversation.waha ? root + "/assistant" : null,
  );
  const price = info.data?.can_draft && info.data.budget.prices.draft;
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
      {!text && price && (
        <Draft
          key={conversation.messages.at(-1)?.id}
          path={root + "/conversations/" + conversation.id + "/draft"}
          price={price}
          insert={setText}
        />
      )}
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

/** Свободный ответ, пока окно провайдера открыто; потом — подсказка канала и,
 * если канал их поддерживает, шаблоны. */
function Reply(props: {
  root: string;
  conversation: Conversation;
  onSent: () => void;
}) {
  const { root, conversation, onSent } = props;
  if (conversation.window_open) return <ReplyBox {...props} />;
  return (
    <>
      <p className="small muted reply-closed">{conversation.closed_hint}</p>
      {conversation.templates.length > 0 && (
        <TemplateReply
          path={`${root}/conversations/${conversation.id}/reply`}
          templates={conversation.templates}
          onSent={onSent}
        />
      )}
    </>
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
  const [history, setHistory] = useState<Record<string, ChatMessage[]>>({});
  const load = useMutation();
  function boundary(c: Conversation) {
    return c.id + "-" + c.messages[0]?.id;
  }
  function older(c: Conversation) {
    const cursor = (history[boundary(c)] || [])[0] || c.messages[0];
    if (!cursor) return;
    void load.run(async () => {
      const page = await api<{ items: ChatMessage[] }>(
        path + "?before=" + cursor.id,
      );
      setHistory((h) => ({
        ...h,
        [boundary(c)]: [...page.items, ...(h[boundary(c)] || [])],
      }));
    });
  }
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
            {conversation.message_count >
              conversation.messages.length +
                (history[boundary(conversation)]?.length || 0) && (
              <button
                className="text-button"
                disabled={load.busy}
                onClick={() => older(conversation)}
              >
                Показать более ранние сообщения
              </button>
            )}
            <ErrorAlert message={load.error} />
            {[
              ...(history[boundary(conversation)] || []),
              ...conversation.messages,
            ].map((m) => (
              <Message key={m.id} message={m} />
            ))}
          </div>
          {conversation.channel && !conversation.can_reply && (
            <p className="small muted">
              Для ответа проверьте условия связи и подключение канала.
            </p>
          )}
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
