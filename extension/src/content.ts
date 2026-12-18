import { readerFor } from "./adapters/index.js";
import type { ReadResult } from "./types.js";
import type { SyncResponse } from "./background.js";

const SYNC_DELAY = 3000;
let activeChat = "";
let lastSignature = "";
/** После ошибки не повторяем раньше этого времени (лимит запросов CRM). */
let pausedUntil = 0;
let timer: number | undefined;

function readCurrent(): ReadResult | null {
  try {
    return readerFor(location).read(document);
  } catch {
    return null;
  }
}

function badge(text: string, error = false) {
  let element = document.getElementById("rehub-crm-badge");
  if (!element) {
    element = document.createElement("div");
    element.id = "rehub-crm-badge";
    element.style.cssText =
      "position:fixed;right:16px;bottom:16px;z-index:2147483647;padding:6px 10px;" +
      "border-radius:8px;font:12px system-ui,sans-serif;color:#fff;pointer-events:none;";
    document.documentElement.append(element);
  }
  if (element.textContent !== text) element.textContent = text;
  element.style.background = error ? "#b91c1c" : "#2563eb";
  element.hidden = !text;
}

/** Новые сообщения отмеченного чата передаются через фоновый worker. */
async function syncIfChanged() {
  const read = readCurrent();
  if (activeChat !== (read?.conversation.external_id || "")) {
    activeChat = read?.conversation.external_id || "";
    lastSignature = "";
    pausedUntil = 0;
    badge("");
  }
  if (!read) return;
  const last = read.messages.at(-1);
  const signature = [
    read.conversation.external_id,
    read.messages.length,
    read.messages[0]?.external_id,
    last?.external_id,
    last?.text,
    last?.direction,
  ].join("|");
  if (signature === lastSignature || Date.now() < pausedUntil) return;
  lastSignature = signature;
  let result: SyncResponse;
  try {
    result = (await chrome.runtime.sendMessage({
      type: "rehub:sync",
      read,
    })) as SyncResponse;
  } catch {
    // Расширение обновили или перезапустили: страницу нужно обновить.
    lastSignature = "";
    return badge("CRM: обновите страницу", true);
  }
  if (
    signature !== lastSignature ||
    readCurrent()?.conversation.external_id !== activeChat
  )
    return;
  if (!result?.connected)
    return badge(
      result?.error ? `CRM: ${result.error}` : "",
      Boolean(result?.error),
    );
  if (!result.tracked) return badge("");
  if (result.error) {
    // Повторим после паузы, которую назначил фоновый worker.
    lastSignature = "";
    pausedUntil = Date.now() + (result.retryIn || 60_000);
    window.setTimeout(() => void syncIfChanged(), result.retryIn || 60_000);
    return badge("CRM: ошибка синхронизации", true);
  }
  pausedUntil = 0;
  badge(
    result.created
      ? `CRM: отслеживается · новых сообщений ${result.created}`
      : "CRM: отслеживается",
  );
}

// Мессенджеры меняют страницу постоянно (статус «в сети», «печатает…»),
// поэтому проверяем не чаще раза в SYNC_DELAY, а не откладываем бесконечно.
new MutationObserver(() => {
  if (timer !== undefined) return;
  timer = window.setTimeout(() => {
    timer = undefined;
    void syncIfChanged();
  }, SYNC_DELAY);
}).observe(document.body, {
  childList: true,
  subtree: true,
  characterData: true,
});

void syncIfChanged();

chrome.runtime.onMessage.addListener(
  (request: { type: string }, _sender, respond) => {
    if (request?.type === "rehub:chat") {
      try {
        const { source, conversation, messages, warnings } =
          readerFor(location).read(document);
        respond({
          ok: true,
          result: { source, conversation, count: messages.length, warnings },
        });
      } catch (error) {
        respond({
          ok: false,
          error: error instanceof Error ? error.message : "Откройте диалог.",
        });
      }
      return;
    }
    if (request?.type === "rehub:read") {
      try {
        respond({ ok: true, result: readerFor(location).read(document) });
      } catch (error) {
        respond({
          ok: false,
          error:
            error instanceof Error
              ? error.message
              : "Не удалось прочитать диалог.",
        });
      }
    }
    if (request?.type === "rehub:resync") {
      lastSignature = "";
      pausedUntil = 0;
      void syncIfChanged().then(
        () => respond({ ok: true }),
        () => respond({ ok: false }),
      );
      return true;
    }
  },
);
