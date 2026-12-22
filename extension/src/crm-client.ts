import type { ReadResult, Source } from "./types.js";
import type { Settings } from "./settings.js";

export type LeadOption = {
  id: string;
  title: string;
  client_name: string;
  stage: string;
};
export type ChatStatus = {
  tracked: boolean;
  server?: boolean;
  channel?: string;
  conversation_id?: string;
  lead?: { id: string; title: string; client_name: string };
  message_count?: number;
};
export type ImportResult = {
  created: number;
  duplicates: number;
  lead_id: string;
};
export type ChatRef = { source: Source; external_id: string };

export type Options = {
  company_id: string;
  branch_id: string;
  branches: { id: string; name: string }[];
  stages: { id: string; name: string; kind: string }[];
};
export type Task = {
  id: string;
  version: number;
  title: string;
  kind_label: string;
  due_at: string;
  overdue: boolean;
  aftercare: boolean;
};
export type Lead = {
  id: string;
  version: number;
  title: string;
  client_name: string;
  caller_name: string;
  caller_relationship: string;
  stage: string;
  stage_label: string;
  stage_kind: string;
  assignee_name: string;
  language: string;
  contact_target: string;
  contact_hours: string;
  preferred_channel: string;
  branch_id: string;
  waiting_branch_id: string;
  waiting_branch_name: string;
  deferred_until: string;
  next_contact_at: string;
  refusal_reason: string;
  urgent: boolean;
  awaiting_reply_since: string;
};
export type AgentRun = {
  id: string;
  status: string;
  result: {
    summary?: string;
    next_step?: string;
    draft?: string;
    sources?: string[];
    search_mode?: string;
    automatic?: string[];
    handoff?: boolean;
  };
};
export type Card = {
  server_chat?: string;
  assistant?: Partial<
    Record<"analysis" | "draft", { price: number; run: AgentRun | null }>
  >;
  warning: string;
  lead: Lead;
  tasks: Task[];
  cancelled: Task[];
  total: number;
};
export type NewLeadPerson = {
  caller_name: string;
  relationship: string;
  phone: string;
};

const LIMIT = 10000;

export class CrmError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

/** Запросы к API расширения: только ключ, без cookie браузера. */
export class CrmClient {
  constructor(private settings: Settings) {}

  private async call<T>(path: string, body?: unknown): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`${this.settings.crmUrl}/api/ext/${path}`, {
        method: body === undefined ? "GET" : "POST",
        credentials: "omit",
        headers: {
          Authorization: `Bearer ${this.settings.key}`,
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new CrmError("CRM недоступна. Проверьте подключение.", 0);
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok)
      throw new CrmError(
        data.error || "CRM отклонила запрос.",
        response.status,
      );
    return data as T;
  }

  session() {
    return this.call<{
      company: string;
      user: string;
      workspace: Options | null;
    }>("session/");
  }

  leads(query: string) {
    return this.call<{ items: LeadOption[] }>("leads/", { q: query });
  }

  match(phone: string) {
    return this.call<{ items: LeadOption[] }>("match/", { phone });
  }

  /** POST, а не GET: идентификатор чата (для WhatsApp — номер) не должен
   *  попадать в журналы адресов сервера. */
  status(chat: ChatRef) {
    return this.call<ChatStatus>("conversations/lookup/", chat);
  }

  track(chat: ChatRef, title: string, leadId: string) {
    return this.call<ChatStatus>("conversations/track/", {
      ...chat,
      title,
      lead_id: leadId,
    });
  }

  /** Новое обращение прямо из чата: CRM создаёт заявку и включает отслеживание. */
  createLead(chat: ChatRef, title: string, person: NewLeadPerson) {
    return this.call<ChatStatus>("inquiries/", {
      ...chat,
      title: title.slice(0, 200),
      ...person,
    });
  }

  async workspace(
    chat: ChatRef,
    lead_id: string,
    data: Record<string, unknown> = {},
  ) {
    const body = { ...data, ...chat, lead_id };
    if (typeof data.operation !== "string")
      return this.call<Card>("workspace/", body);
    const key = "ai:" + lead_id + ":" + String(data.action);
    const operation =
      (await chrome.storage.session.get(key))[key] || data.operation;
    await chrome.storage.session.set({ [key]: operation });
    try {
      const result = await this.call<Card>("workspace/", {
        ...body,
        operation,
      });
      if (!result.lead) throw new CrmError("Повторите запрос", 502);
      await chrome.storage.session.remove(key);
      return result;
    } catch (error) {
      if (
        error instanceof CrmError &&
        error.status >= 400 &&
        error.status < 500 &&
        error.status !== 408
      )
        await chrome.storage.session.remove(key);
      throw error;
    }
  }

  untrack(chat: ChatRef) {
    return this.call<ChatStatus>("conversations/untrack/", chat);
  }

  async importFragment(read: ReadResult, leadId: string) {
    const batches = splitMessages(read.messages);
    let created = 0;
    for (const [index, messages] of batches.entries()) {
      const historyOnly = index < batches.length - 1;
      const result = await this.call<ImportResult>("imports/", {
        idempotency_key: await fragmentKey({ ...read, messages }, historyOnly),
        source: read.source,
        lead_id: leadId,
        conversation: {
          external_id: read.conversation.external_id.slice(0, 200),
          title: read.conversation.title.slice(0, 200) || "Диалог",
        },
        messages,
        history_only: historyOnly,
        history_note: read.note.slice(0, 300),
      });
      created += result.created;
    }
    return { created };
  }
}

// Резервируем место для заголовка диалога и ключа операции.
export function splitMessages(messages: ReadResult["messages"]) {
  const encoder = new TextEncoder();
  const groups: ReadResult["messages"][] = [];
  const occurrences = new Map<string, number>();
  let group: ReadResult["messages"] = [],
    bytes = 0;
  for (const raw of messages) {
    const m = {
      ...raw,
      external_id: raw.external_id?.slice(0, 200),
      author: raw.author.slice(0, 200),
      text:
        raw.text.length > LIMIT
          ? Array.from(raw.text)
              .slice(0, LIMIT - 1)
              .join("") + "…"
          : raw.text,
    };
    if (!m.external_id) {
      const key = JSON.stringify([
        m.direction,
        m.author.trim(),
        m.sent_at,
        m.text.trim(),
      ]);
      m.occurrence = (occurrences.get(key) || 0) + 1;
      occurrences.set(key, m.occurrence);
    }
    const size = encoder.encode(JSON.stringify(m)).byteLength + 1;
    if (group.length >= 500 || bytes + size > 1900000) {
      groups.push(group);
      group = [];
      bytes = 0;
    }
    group.push(m);
    bytes += size;
  }
  if (group.length) groups.push(group);
  return groups;
}

/** Детерминированный ключ повтора: тот же фрагмент даёт тот же ключ,
 *  поэтому повтор после потери ответа не создаёт дублей. */
export async function fragmentKey(read: ReadResult, historyOnly = false) {
  const material = JSON.stringify([
    read.source,
    read.conversation.external_id,
    historyOnly,
    read.messages.map((m) => [
      m.occurrence,
      m.external_id || "",
      m.direction,
      m.author,
      m.sent_at,
      m.text,
      m.has_attachment,
    ]),
  ]);
  const hash = new Uint8Array(
    await crypto.subtle.digest("SHA-256", new TextEncoder().encode(material)),
  );
  const hex = Array.from(hash.slice(0, 16), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** Номер собеседника WhatsApp из идентификатора чата 77001234567@c.us. */
export function chatPhone(read: Pick<ReadResult, "source" | "conversation">) {
  const match = read.conversation.external_id.match(
    /^(\d{6,15})@(?:c\.us|s\.whatsapp\.net)$/,
  );
  return read.source === "whatsapp" && match ? match[1] : "";
}
