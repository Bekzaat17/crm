"use client";
import { api } from "@/lib/api";
import type { ChannelAccount, WhatsAppTemplate } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";

/** Шаблоны WhatsApp, одобренные в кабинете Meta: имя, язык и текст с {{1}}. */
export function ChannelTemplates({
  root,
  account,
  onSaved,
}: {
  root: string;
  account: ChannelAccount;
  onSaved: () => void;
}) {
  const { busy, error, run } = useMutation(onSaved);
  const save = (templates: WhatsAppTemplate[]) =>
    run(() =>
      api(`${root}/channels/${account.id}`, {
        templates,
        version: account.version,
      }),
    );
  return (
    <div className="channel-templates">
      <p className="small muted">
        Если клиент писал больше суток назад, WhatsApp разрешает отправить
        только одобренный шаблон. Создайте шаблон в кабинете Meta и перенесите
        сюда его имя, язык и текст; переменные обозначаются {"{{1}}"}, {"{{2}}"}{" "}
        и так далее.
      </p>
      <ErrorAlert message={error} />
      {account.templates.map((template, index) => (
        <div
          key={`${template.name}-${template.language}`}
          className="template-row"
        >
          <div>
            <strong>{template.name}</strong>{" "}
            <span className="small muted">{template.language}</span>
            <p className="small">{template.text}</p>
          </div>
          <button
            className="text-button danger-text"
            disabled={busy}
            onClick={() =>
              void save(account.templates.filter((_, i) => i !== index))
            }
          >
            Удалить
          </button>
        </div>
      ))}
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          const data = fields(e.currentTarget);
          void save([
            ...account.templates,
            {
              name: String(data.name),
              language: String(data.language || "ru"),
              text: String(data.text),
            },
          ]);
        }}
      >
        <div className="form-grid">
          <label>
            Имя шаблона в Meta
            <input
              name="name"
              required
              pattern="[a-z0-9_]+"
              title="Латинские строчные буквы, цифры и «_»"
              placeholder="follow_up"
            />
          </label>
          <label>
            Язык
            <input name="language" required defaultValue="ru" />
          </label>
        </div>
        <label>
          Текст шаблона
          <textarea
            name="text"
            rows={3}
            required
            maxLength={1024}
            placeholder="Здравствуйте, {{1}}! Это реабилитационный центр. Удобно поговорить сегодня?"
          />
        </label>
        <button className="button secondary" disabled={busy}>
          Добавить шаблон
        </button>
      </form>
    </div>
  );
}
