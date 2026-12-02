"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { WhatsAppTemplate } from "@/lib/types";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";

const VARIABLE = /\{\{(\d+)\}\}/g;

/** Сколько переменных в шаблоне: они нумеруются подряд с {{1}}. */
function variableCount(text: string) {
  return Math.max(0, ...[...text.matchAll(VARIABLE)].map((m) => Number(m[1])));
}

/** Ответ шаблоном WhatsApp, когда окно свободного ответа закрыто. */
export function TemplateReply({
  path,
  templates,
  onSent,
}: {
  path: string;
  templates: WhatsAppTemplate[];
  onSent: () => void;
}) {
  const [index, setIndex] = useState(0);
  const [values, setValues] = useState<string[]>([]);
  const { busy, error, run } = useMutation(onSent);
  // Список мог сократиться после изменения настроек канала.
  const template = templates[index] || templates[0];
  const count = variableCount(template.text);
  const params = Array.from({ length: count }, (_, i) => values[i] || "");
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
      <p className="small muted">
        Клиент писал больше суток назад: WhatsApp разрешает ответить только
        одобренным шаблоном.
      </p>
      <ErrorAlert message={error} />
      <label>
        Шаблон
        <select
          value={templates.indexOf(template)}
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
