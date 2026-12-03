"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { ReplyTemplate } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";

const VARIABLE = /\{\{(\d+)\}\}/g;

/** Ответ шаблоном WhatsApp, когда окно свободного ответа закрыто. */
export function TemplateReply({
  path,
  templates,
  onSent,
}: {
  path: string;
  templates: ReplyTemplate[];
  onSent: () => void;
}) {
  const [index, setIndex] = useState(0);
  const [values, setValues] = useState<string[]>([]);
  const { busy, error, run } = useMutation(onSent);
  // Список мог сократиться после изменения настроек канала.
  const current = index < templates.length ? index : 0;
  const template = templates[current];
  const params = Array.from(
    { length: template.variables },
    (_, i) => values[i] || "",
  );
  const preview = template.text.replace(
    VARIABLE,
    (whole, n) => params[Number(n) - 1] || whole,
  );
  return (
    <form
      className="template-reply"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          await api(path, {
            template: {
              name: template.name,
              language: template.language,
              params,
            },
          });
          setValues([]);
        });
      }}
    >
      <ErrorAlert message={error} />
      <label>
        Шаблон
        <select
          value={current}
          onChange={(e) => {
            setIndex(Number(e.target.value));
            setValues([]);
          }}
        >
          {templates.map((t, i) => (
            <option key={`${t.name}-${t.language}`} value={i}>
              {t.name} ({t.language})
            </option>
          ))}
        </select>
      </label>
      {params.map((value, i) => (
        <label key={i}>
          Значение {`{{${i + 1}}}`}
          <input
            required
            maxLength={200}
            value={value}
            onChange={(e) =>
              setValues((old) => {
                const next = [...old];
                next[i] = e.target.value;
                return next;
              })
            }
          />
        </label>
      ))}
      <p className="template-preview">{preview}</p>
      <button className="button primary" disabled={busy}>
        Отправить шаблон
      </button>
    </form>
  );
}
