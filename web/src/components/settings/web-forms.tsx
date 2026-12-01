"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { PipelineMeta, WebForm } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";

/** Готовый код для сайта: форма, ловушка для ботов и UTM-метки страницы. */
function snippet(endpoint: string) {
  return `<form id="rehub-form">
  <input name="name" placeholder="Ваше имя" required>
  <input name="phone" type="tel" placeholder="Телефон" required>
  <textarea name="comment" placeholder="Сообщение"></textarea>
  <input name="website" tabindex="-1" autocomplete="off" aria-hidden="true"
         style="position:absolute;left:-9999px">
  <button type="submit">Отправить</button>
  <p data-rehub-status></p>
</form>
<script>
(function () {
  var form = document.getElementById("rehub-form");
  var status = form.querySelector("[data-rehub-status]");
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var data = Object.fromEntries(new FormData(form));
    var query = new URLSearchParams(location.search);
    ["utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"]
      .forEach(function (key) { if (query.get(key)) data[key] = query.get(key); });
    data.page = location.origin + location.pathname;
    fetch("${endpoint}", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data)
    })
      .then(function (response) { return response.json(); })
      .then(function (result) {
        status.textContent = result.message || result.error;
        if (result.message) form.reset();
      })
      .catch(function () { status.textContent = "Не удалось отправить. Позвоните нам."; });
  });
})();
</script>`;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="button secondary"
      onClick={() =>
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        })
      }
    >
      {copied ? "Скопировано" : "Скопировать код"}
    </button>
  );
}

function FormCard({
  root,
  form,
  meta,
  onSaved,
}: {
  root: string;
  form: WebForm;
  meta: PipelineMeta;
  onSaved: () => void;
}) {
  const { busy, error, run } = useMutation(onSaved);
  const [showCode, setShowCode] = useState(false);
  const path = `${root}/web-forms/${form.id}`;
  // Адрес CRM, на котором открыт кабинет: формы шлют заявки на тот же домен.
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const endpoint = `${origin}/api/public/forms/${form.public_key}`;
  const save = (data: Record<string, unknown>) =>
    run(() => api(path, { ...data, version: form.version }));
  return (
    <div className={`web-form ${form.is_active ? "" : "archived"}`}>
      <ErrorAlert message={error} />
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save(fields(e.currentTarget));
        }}
      >
        <div className="form-grid">
          <label>
            Название
            <input
              name="name"
              required
              maxLength={120}
              defaultValue={form.name}
            />
          </label>
          <label>
            Источник заявок
            <select name="source" defaultValue={form.source}>
              <option value="">Не указан</option>
              {form.source && !meta.sources.includes(form.source) && (
                <option value={form.source}>{form.source} (архив)</option>
              )}
              {meta.sources.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label>
          Филиал
          <select name="branch_id" defaultValue={form.branch_id}>
            {meta.branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </label>
        <div className="task-actions">
          <button className="button primary" disabled={busy}>
            Сохранить
          </button>
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={() => void save({ is_active: !form.is_active })}
          >
            {form.is_active ? "Отключить" : "Включить"}
          </button>
          <button
            type="button"
            className="button secondary"
            onClick={() => setShowCode((v) => !v)}
          >
            {showCode ? "Скрыть код" : "Код для сайта"}
          </button>
        </div>
      </form>
      {showCode && (
        <div className="web-form-code">
          <p className="small muted">
            Вставьте код на страницу сайта. Конструкторы сайтов (Tilda и другие)
            могут отправлять заявки вебхуком на адрес <code>{endpoint}</code> с
            полями <code>name</code>, <code>phone</code> и <code>comment</code>.
          </p>
          <textarea readOnly rows={12} value={snippet(endpoint)} />
          <div className="task-actions">
            <CopyButton text={snippet(endpoint)} />
            <button
              type="button"
              className="text-button danger-text"
              disabled={busy}
              onClick={() =>
                window.confirm(
                  "Старый код на сайте перестанет принимать заявки. Сменить ключ?",
                ) && void run(() => api(`${path}/rotate`, {}))
              }
            >
              Сменить ключ формы
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Формы заявок для сайта центра. */
export function WebForms({
  root,
  meta,
  forms,
  onSaved,
}: {
  root: string;
  meta: PipelineMeta;
  forms: WebForm[] | null;
  onSaved: () => void;
}) {
  const create = useMutation(onSaved);
  return (
    <article className="card sales-section">
      <div className="section-title">
        <h2>Формы для сайта</h2>
      </div>
      <p className="card-intro">
        Заявка с сайта сразу попадает во «Входящие» с источником и UTM-метками
        рекламы. Повторная отправка того же номера в течение 30 минут не создаёт
        дубль.
      </p>
      {!forms ? (
        <LoadingState />
      ) : (
        forms.map((form) => (
          <FormCard
            key={`${form.id}-${form.version}`}
            root={root}
            form={form}
            meta={meta}
            onSaved={onSaved}
          />
        ))
      )}
      <ErrorAlert message={create.error} />
      <button
        className="button secondary"
        disabled={create.busy}
        onClick={() =>
          void create.run(() =>
            api(`${root}/web-forms`, { name: "Форма на сайте" }),
          )
        }
      >
        Добавить форму
      </button>
    </article>
  );
}
