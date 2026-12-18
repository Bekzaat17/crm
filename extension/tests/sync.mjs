import assert from "node:assert/strict";
import test from "node:test";
import { CrmClient } from "../dist/crm-client.js";

test("повтор фрагментов, одинаковый текст и ограничение байтов", async (t) => {
  const bodies = [];
  t.mock.method(globalThis, "fetch", async (_, { body }) => {
    assert.ok(Buffer.byteLength(body) <= 2 * 1024 * 1024);
    const part = JSON.parse(body);
    bodies.push(part);
    return Response.json({ created: part.messages.length });
  });
  const client = new CrmClient({ crmUrl: "http://localhost", key: "test" });
  const read = {
    source: "whatsapp",
    conversation: { title: "QA", external_id: "qa" },
    note: "",
    messages: Array.from({ length: 750 }, (_, i) => ({
      author: "QA",
      direction: "in",
      text: i < 550 ? "Да" : "Я".repeat(9999),
      sent_at: null,
      has_attachment: false,
    })),
  };
  assert.equal((await client.importFragment(read, "lead")).created, 750);
  assert.ok(bodies.length >= 3);
  assert.ok(bodies.every((b) => b.messages.length <= 500));
  assert.equal(bodies.flatMap((b) => b.messages)[549].occurrence, 550);
  assert.ok(bodies.slice(0, -1).every((b) => b.history_only));
  assert.equal(bodies.at(-1).history_only, false);
  const keys = bodies.splice(0).map((b) => b.idempotency_key);
  await client.importFragment(read, "lead");
  assert.deepEqual(
    bodies.map((b) => b.idempotency_key),
    keys,
  );
});

test("авторизация запускает синхронизацию открытого чата", async () => {
  let receive;
  const requests = [];
  globalThis.chrome = {
    identity: {
      getRedirectURL: () => "https://example.test/",
      launchWebAuthFlow: async ({ url }) =>
        "https://example.test/#token=test&state=" +
        new URL(url).searchParams.get("state"),
    },
    runtime: {
      onMessage: {
        addListener: (f) => {
          receive = f;
        },
      },
    },
    sidePanel: { setPanelBehavior: async () => {} },
    storage: { local: { set: async () => {} } },
    action: { setBadgeText: async () => {} },
    tabs: {
      query: async () => [{ id: 4 }],
      sendMessage: async (id, msg) => requests.push([id, msg.type]),
    },
  };
  await import("../dist/background.js");
  const result = await new Promise((resolve) =>
    receive({ type: "rehub:login" }, { id: chrome.runtime.id }, resolve),
  );
  assert.equal(result.ok, true);
  assert.deepEqual(requests, [[4, "rehub:resync"]]);
});
