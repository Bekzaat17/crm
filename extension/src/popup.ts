import {
  CrmClient,
  CrmError,
  chatPhone,
  type Options,
  type ChatStatus,
  type Card,
  type LeadOption,
} from "./crm-client.js";
import { loadSettings } from "./settings.js";
import type { ReadResult } from "./types.js";
import {
  button,
  choose,
  details,
  el,
  field,
  form,
  group,
  input,
  preferences,
} from "./controls.js";
import { renderCard, showAssistant } from "./card.js";

type Chat = Pick<ReadResult, "source" | "conversation" | "warnings"> & {
  count: number;
  tab: number;
};
const $ = (id: string) => document.getElementById(id)!;
const panel = $("panel");
let client: CrmClient, options: Options;
let active: Chat | undefined;
let ready = false,
  polling = false,
  generation = 0;
const ref = (chat: Chat) => ({
  source: chat.source,
  external_id: chat.conversation.external_id,
});
const same = (a: Chat | undefined, b: Chat) =>
  a?.tab === b.tab &&
  a.source === b.source &&
  a.conversation.external_id === b.conversation.external_id;
function status(text = "", error = false) {
  $("status").textContent = text;
  if (error) window.scrollTo(0, 0);
  $("status").className = error ? "error" : "";
}
function report(error: unknown) {
  if (error instanceof CrmError && error.status === 401) {
    reset();
    ready = false;
    $("login").hidden = false;
    $("account").textContent = "";
  }
  status(error instanceof Error ? error.message : "Обновите панель.", true);
}
function reset() {
  generation++;
  active = undefined;
  shown = undefined;
  changed = false;
  panel.inert = false;
  panel.replaceChildren();
  status();
}
async function current(): Promise<Chat> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const result = tab?.id
    ? await chrome.tabs
        .sendMessage(tab.id, { type: "rehub:chat" })
        .catch(() => null)
    : null;
  if (!result?.ok)
    throw Error(
      result?.error ||
        "Откройте чат WhatsApp Web, Telegram Web или Instagram. После установки обновите вкладку.",
    );
  return { ...result.result, tab: tab.id };
}
async function guard(chat: Chat, job: () => Promise<void>) {
  if (active !== chat || panel.inert) return;
  panel.inert = true;
  status("Сохраняем…");
  try {
    const now = await current();
    if (active !== chat || !same(chat, now))
      throw Error("Чат изменился. Проверьте собеседника.");
    await job();
  } catch (e) {
    if (active === chat) {
      if (e instanceof CrmError && [403, 404].includes(e.status)) reset();
      report(e);
    }
  } finally {
    if (active === chat) panel.inert = false;
  }
}
async function sync(chat: Chat) {
  await chrome.runtime.sendMessage({ type: "rehub:status-changed" });
  await chrome.tabs
    .sendMessage(chat.tab, { type: "rehub:resync" })
    .catch(() => null);
}
function heading(chat: Chat) {
  const h = el("div");
  h.append(
    el("h2", chat.conversation.title),
    el("p", chat.source + " · сообщений на странице " + chat.count),
  );
  panel.replaceChildren(h);
  window.scrollTo(0, 0);
}
let shown: Card | undefined;
let changed = false;
// Черновики существуют только в открытой карточке. Переносим лишь изменённые поля.
type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
function drafts(submitted: string) {
  const saved = new Map<string, Map<string, string>>();
  for (const form of panel.querySelectorAll("form")) {
    const key = form.querySelector<Field>("[name]")?.name;
    if (!key || key === submitted) continue;
    for (const control of form.querySelectorAll<Field>("[data-dirty]")) {
      if (!saved.has(key)) saved.set(key, new Map());
      saved.get(key)!.set(control.name, control.value);
    }
  }
  return () => {
    for (const form of panel.querySelectorAll("form")) {
      const values = saved.get(form.querySelector<Field>("[name]")?.name || "");
      if (!values) continue;
      for (const field of form.querySelectorAll<Field>("[name]")) {
        const value = values.get(field.name);
        if (value === undefined) continue;
        if (
          field instanceof HTMLSelectElement &&
          !Array.from(field.options).some(
            (o) => o.value === value && !o.disabled,
          )
        )
          continue;
        field.value = value;
        field.dataset.dirty = "1";
        field.dispatchEvent(new Event("change"));
        changed = true;
      }
      const box = form.closest("details");
      if (box) box.open = true;
    }
  };
}
panel.addEventListener("input", (event) => {
  if (event.target instanceof HTMLElement) event.target.dataset.dirty = "1";
  changed = true;
});
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (
    sender.id !== chrome.runtime.id ||
    msg.type !== "rehub:imported" ||
    !active ||
    !shown ||
    panel.inert ||
    msg.source !== active.source ||
    msg.external_id !== active.conversation.external_id
  )
    return;
  const chat = active,
    card = shown;
  if (changed) {
    status("Есть новые сообщения. Сохраните изменения и обновите карточку.");
    return;
  }
  void client
    .workspace(ref(chat), card.lead.id, { server_chat: card.server_chat })
    .then((result) => {
      if (active === chat && shown === card && !panel.inert && !changed) {
        if (
          card.lead.awaiting_reply_since !== result.lead.awaiting_reply_since ||
          card.lead.deferred_until !== result.lead.deferred_until
        )
          cardView(chat, result);
      }
    })
    .catch((e) => {
      if (active === chat) {
        reset();
        report(e);
      }
    });
});
function cardView(chat: Chat, card: Card) {
  if (active !== chat) return;
  shown = card;
  changed = false;
  heading(chat);
  const execute: Parameters<typeof renderCard>[3] = (action, data, text) =>
    void guard(chat, async () => {
      const key =
        action === "edit"
          ? "stage" in data
            ? "stage"
            : "contact_target"
          : action === "task"
            ? "kind"
            : action === "comment"
              ? "text"
              : action === "call"
                ? "outcome"
                : "";
      const restore = drafts(key);
      const updated = await client.workspace(ref(chat), card.lead.id, {
        server_chat: card.server_chat,
        ...data,
        action,
        version: card.lead.version,
      });
      if (active !== chat) return;
      cardView(chat, updated);
      if (updated.lead.id === card.lead.id) restore();
      else await sync(chat);
      status(text);
    });
  async function verify(id: string) {
    if (active !== chat || shown !== card || !same(chat, await current()))
      return false;
    const latest = await client.workspace(ref(chat), card.lead.id, {
      server_chat: card.server_chat,
    });
    return (
      active === chat &&
      shown === card &&
      latest.assistant?.draft?.run?.id === id
    );
  }
  renderCard(panel, card, options, execute, verify);
  const pending = () =>
    Object.values(card.assistant || {}).some(
      (agent) =>
        agent?.run &&
        ["pending", "sending", "retry"].includes(agent.run.status),
    );
  async function refreshAssistant() {
    if (active !== chat || shown !== card || !pending()) return;
    try {
      const now = await current();
      if (active !== chat || shown !== card || !same(chat, now)) return;
      const updated = await client.workspace(ref(chat), card.lead.id, {
        server_chat: card.server_chat,
      });
      if (active !== chat || shown !== card) return;
      card.assistant = updated.assistant;
      const box = panel.querySelector<HTMLElement>("#assistant");
      if (box) showAssistant(box, card, execute, verify);
      if (pending()) window.setTimeout(refreshAssistant, 6000);
      else status();
    } catch (error) {
      if (active === chat && shown === card) report(error);
    }
  }
  if (pending()) window.setTimeout(refreshAssistant, 3000);
  if (card.server_chat) {
    panel.append(el("p", "Историю синхронизирует CRM через WhatsApp по QR."));
    return;
  }
  panel.append(
    details(
      "Синхронизация включена",
      el("p", "Пока открыт чат, загруженные сообщения передаются в CRM."),
      ...chat.warnings.map((w) => el("p", w)),
      button(
        "Синхронизировать сейчас",
        () =>
          void guard(chat, async () => {
            await sync(chat);
            if (chat === active) status("Запрошена синхронизация");
          }),
      ),
      button(
        "Отключить синхронизацию",
        () => {
          if (
            !confirm(
              "Остановить передачу? Сохранённая переписка останется в карточке.",
            )
          )
            return;
          void guard(chat, async () => {
            const result = await client.untrack(ref(chat));
            await sync(chat);
            await display(chat, result);
          });
        },
        "danger",
      ),
    ),
  );
}
async function display(chat: Chat, state: ChatStatus) {
  if (active !== chat) return;
  if (state.server) {
    shown = undefined;
    heading(chat);
    status();
    const lead = state.lead;
    if (!lead) {
      panel.append(
        el(
          "p",
          "WhatsApp подключён по QR. Дождитесь синхронизации или откройте нужный диалог в CRM.",
        ),
      );
      return;
    }
    panel.append(
      el("p", state.channel || "WhatsApp CRM"),
      button(
        "Открыть карточку · " + lead.title,
        () =>
          void guard(chat, async () => {
            const data = await client.workspace(ref(chat), lead.id, {
              server_chat: state.conversation_id,
            });
            if (active === chat) cardView(chat, data);
          }),
        "primary",
      ),
    );
    return;
  }
  if (state.tracked && state.lead) {
    const data = await client.workspace(ref(chat), state.lead.id);
    if (chat === active) {
      cardView(chat, data);
      status();
    }
    return;
  }
  shown = undefined;
  heading(chat);
  status();
  const box = el("section"),
    phone = chatPhone(chat);
  panel.append(box);
  const connect = (job: () => Promise<ChatStatus>) =>
    void guard(chat, async () => {
      const result = await job();
      await sync(chat);
      await display(chat, result);
    });
  const track = (id: string) =>
    connect(() =>
      client.track(ref(chat), chat.conversation.title.slice(0, 200), id),
    );
  const notice = el(
    "p",
    "После привязки загруженные и новые сообщения этого чата будут передаваться в CRM, пока он открыт.",
  );
  if (state.lead) {
    box.append(
      el("strong", state.lead.client_name + " · " + state.lead.title),
      el("p", "Синхронизация выключена. История сохранена."),
      notice,
      button("Возобновить", () => track(state.lead!.id), "primary"),
    );
    return;
  }
  const search = input("q", "", "search", false, 160);
  search.placeholder = "Имя, телефон или название";
  const select = choose("lead", []),
    note = el("p");
  const link = button(
    "Привязать и синхронизировать",
    () => {
      if (select.value) track(select.value);
    },
    "primary",
  );
  const fill = (items: LeadOption[]) => {
    select.replaceChildren(
      new Option("Выберите обращение", ""),
      ...items.map(
        (l) =>
          new Option(l.client_name + " · " + l.title + " · " + l.stage, l.id),
      ),
    );
    select.hidden = !items.length;
    link.disabled = true;
    link.hidden = !items.length;
  };
  select.onchange = () => (link.disabled = !select.value);
  fill([]);
  box.append(field("Найти обращение", search), note, select, notice, link);
  const person = input(
    "caller_name",
    chat.conversation.title.slice(0, 240),
    "text",
    true,
  );
  const number = input("phone", phone ? "+" + phone : "", "tel", false, 40);
  const rel = choose("relationship", [
    ["", "Сам пациент"],
    ...[
      "Мать",
      "Отец",
      "Жена",
      "Муж",
      "Сын",
      "Дочь",
      "Брат",
      "Сестра",
      "Другой родственник",
      "Друг или знакомый",
    ].map((v) => [v, v]),
  ]);
  const patient = input("patient_name"),
    pref = preferences();
  rel.onchange = () => {
    patient.parentElement!.hidden = patient.disabled = !rel.value;
    pref.caller(!!rel.value);
  };
  const branch = choose(
    "branch_id",
    options.branches.map((b) => [b.id, b.name]),
    options.branch_id,
  );
  branch.required = true;
  const create = details(
    "Новая заявка",
    form(
      "Создать и синхронизировать",
      (d) =>
        connect(() =>
          client.createLead(ref(chat), chat.conversation.title, {
            ...d,
            caller_name: d.caller_name,
            phone: d.phone,
            relationship: d.relationship,
          }),
        ),
      field("Кто пишет", person),
      field("Телефон собеседника", number),
      field("Кто обращается", rel),
      field("Имя пациента, если известно", patient),
      field("Филиал", branch),
      details("Условия связи", ...pref.fields),
      el("p", "Вы станете ответственным. " + notice.textContent),
    ),
  );
  panel.append(create);
  rel.dispatchEvent(new Event("change"));
  let seq = 0;
  async function find() {
    const n = ++seq,
      q = search.value.trim();
    fill([]);
    note.textContent = "Ищем…";
    try {
      const items = q
        ? (await client.leads(q)).items
        : phone
          ? (await client.match(phone)).items
          : [];
      if (n !== seq || active !== chat) return;
      fill(items);
      note.textContent = items.length
        ? q
          ? "Выберите нужную карточку."
          : "Есть совпадения по номеру. Проверьте, кто пишет."
        : q || phone
          ? "Совпадений нет. Проверьте имя перед созданием."
          : "Введите имя или номер для поиска.";
      if (n === 1 && !items.length) create.open = true;
    } catch (e) {
      if (active === chat && n === seq) report(e);
    }
  }
  let timer = 0;
  search.oninput = () => {
    seq++;
    fill([]);
    clearTimeout(timer);
    timer = window.setTimeout(() => void find(), 300);
  };
  await find();
}
async function check() {
  if (!ready || polling) return;
  const epoch = generation;
  polling = true;
  try {
    const chat = await current();
    if (epoch !== generation) return;
    if (same(active, chat)) {
      if (active && active.count !== chat.count) {
        active.count = chat.count;
        const meta = panel.querySelector("div > p");
        if (meta)
          meta.textContent =
            chat.source + " · сообщений на странице " + chat.count;
      }
      return;
    }
    reset();
    active = chat;
    status("Загружаем обращение…");
    void client
      .status(ref(chat))
      .then((result) => display(chat, result))
      .catch((e) => {
        if (active === chat) report(e);
      });
  } catch (e) {
    if (epoch === generation) {
      if (active) reset();
      report(e);
    }
  } finally {
    polling = false;
  }
}
async function start() {
  reset();
  ready = false;
  const epoch = generation;
  const settings = await loadSettings();
  if (epoch !== generation) return;
  $("account").textContent = "";
  $("login").hidden = !!settings.key;
  $("logout").hidden = !settings.key;
  if (!settings.key) {
    status("Войдите и откройте личный чат в мессенджере.");
    return;
  }
  client = new CrmClient(settings);
  try {
    const session = await client.session();
    if (epoch !== generation) return;
    $("account").textContent = session.company + " · " + session.user;
    if (!session.workspace) {
      status("Для управления обращениями выйдите и войдите заново.");
      return;
    }
    options = session.workspace;
    ready = true;
    await check();
  } catch (e) {
    if (epoch === generation) report(e);
  }
}
$("refresh").onclick = () => void start();
$("logout").onclick = async () => {
  reset();
  ready = false;
  await chrome.runtime.sendMessage({ type: "rehub:logout" });
  await start();
};
$("login").onclick = async () => {
  status("Подтвердите доступ в окне CRM…");
  const result = await chrome.runtime.sendMessage({ type: "rehub:login" });
  if (result?.ok) await start();
  else status(result?.error || "Вход не выполнен.", true);
};
chrome.tabs.onActivated.addListener(() => void check());
window.setInterval(() => void check(), 900);
void start();
