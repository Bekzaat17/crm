import { useRef, useState } from "react";
import { upload, errorMessage } from "@/lib/api";
import type { AssistantInfo, KnowledgeItem } from "@/lib/types";
import { useCompany } from "@/components/workspace/company-context";

export function libraryData(data: object) {
  const form = new FormData();
  form.set(
    "file",
    new Blob([JSON.stringify(data)], { type: "application/json" }),
    "settings.json",
  );
  return form;
}

type Matches = { items: KnowledgeItem[]; semantic: boolean };
type Preview = { items: KnowledgeItem[]; branch: string };

export function KnowledgeTools({
  data,
  rows,
  onChange,
}: {
  data: AssistantInfo;
  rows: KnowledgeItem[];
  onChange: (rows: KnowledgeItem[]) => void;
}) {
  const { root } = useCompany();
  const path = root + "/assistant/library/";
  const file = useRef<HTMLInputElement>(null);
  const [branch, setBranch] = useState("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [results, setResults] = useState<
    Matches & { snapshot: KnowledgeItem[] }
  >();
  const [semantic, setSemantic] = useState(Boolean(data.semantic_installed));
  async function execute(operation: () => Promise<void>) {
    setMessage("");
    setResults(undefined);
    setBusy(true);
    try {
      await operation();
    } catch (e) {
      setMessage(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  function parse() {
    const source = file.current?.files?.[0];
    if (!source) return setMessage("Выберите документ.");
    if (source.size > 5 * 1024 * 1024) return setMessage("Файл больше 5 МБ.");
    const form = new FormData();
    form.set("file", source);
    form.set("branch_id", branch);
    setPreview(undefined);
    void execute(async () => {
      const { items } = await upload<{ items: KnowledgeItem[] }>(
        path + "preview",
        form,
      );

      setPreview({
        items,
        branch,
      });
    });
  }
  const previous = preview
    ? rows.filter(
        (r) =>
          r.branch_id === preview.branch &&
          r.origin &&
          r.origin === preview.items[0].origin,
      )
    : [];
  function accept() {
    if (!preview) return;
    const kept = rows.filter((r) => !previous.includes(r));
    const additions = preview.items.filter(
      (r) =>
        !kept.some(
          (k) =>
            k.branch_id === r.branch_id &&
            k.text === r.text &&
            k.title === r.title,
        ),
    );
    if (kept.length + additions.length > 60)
      return setMessage(
        "Лимит 60 материалов. Уберите лишние строки или разделите документ.",
      );
    if (!additions.length) return setMessage("Эти материалы уже есть в базе.");
    if (
      previous.length &&
      !confirm(
        "Заменить материалы с тем же названием файла? Проверьте список перед сохранением.",
      )
    )
      return;
    onChange([...kept, ...additions]);
    setPreview(undefined);
    setMessage(
      "Добавлено в редактор · " +
        additions.length +
        ". Проверьте текст и сохраните настройки.",
    );
    if (file.current) file.current.value = "";
  }
  return (
    <div
      className="auth-form"
      style={{ minWidth: 0, overflowWrap: "anywhere" }}
    >
      <label>
        Область импорта и проверки
        <select
          value={branch}
          disabled={busy}
          onChange={(e) => {
            setBranch(e.target.value);
            setPreview(undefined);
            setResults(undefined);
            setMessage("");
          }}
        >
          <option value="">Вся компания</option>
          {data.branches?.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Документ до 5 МБ
        <input
          type="file"
          style={{ maxWidth: "100%", minWidth: 0 }}
          accept=".pdf,.docx,.xlsx,.csv"
          ref={file}
          disabled={busy}
          onChange={() => {
            setPreview(undefined);
            setMessage("");
          }}
        />
      </label>
      <span className="small muted">
        PDF с текстом, Word DOCX, прайс XLSX или CSV. Первая строка прайса
        содержит названия столбцов. Замените формулы значениями. Удалите скрытые
        строки и столбцы.
      </span>
      <button
        className="button secondary"
        type="button"
        disabled={busy}
        onClick={parse}
      >
        Извлечь текст
      </button>
      {preview && (
        <div>
          <strong>Проверьте фрагменты · {preview.items.length}</strong>
          <div style={{ maxHeight: 300, overflow: "auto" }}>
            {preview.items.map((item) => (
              <div key={item.title}>
                <strong>{item.title}</strong>
                <p style={{ whiteSpace: "pre-wrap" }}>{item.text}</p>
              </div>
            ))}
          </div>
          {previous.length > 0 && (
            <p>
              Будут заменены материалы ·{" "}
              {previous.map((r) => r.title).join(", ")}
            </p>
          )}
          <button
            className="button secondary"
            type="button"
            disabled={busy}
            onClick={accept}
          >
            {previous.length ? "Заменить в редакторе" : "Добавить в редактор"}
          </button>
        </div>
      )}
      {message && <p role="status">{message}</p>}
      <label>
        Проверка поиска без списания кредитов
        <input
          maxLength={500}
          disabled={busy}
          value={question}
          placeholder="Когда можно приехать к сыну?"
          onChange={(e) => {
            setQuestion(e.target.value);
            setResults(undefined);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.preventDefault();
          }}
        />
      </label>
      {data.semantic_installed && (
        <label className="confirmation-check">
          <input
            type="checkbox"
            disabled={busy}
            checked={semantic}
            onChange={(e) => {
              setSemantic(e.target.checked);
              setResults(undefined);
            }}
          />
          Проверить с локальной моделью
        </label>
      )}
      <button
        className="button secondary"
        type="button"
        disabled={busy || !question.trim() || !rows.length}
        onClick={() =>
          void execute(async () =>
            setResults({
              snapshot: rows,
              ...(await upload<Matches>(
                path + "search",
                libraryData({
                  knowledge: rows,
                  query: question,
                  branch_id: branch,
                  semantic,
                }),
              )),
            }),
          )
        }
      >
        Найти в редакторе
      </button>
      {busy && <span role="status">Обрабатываем…</span>}
      {results && results.snapshot === rows && (
        <div>
          <strong>
            {results.semantic ? "По смыслу и словам" : "По словам"} ·{" "}
            {results.items.length}
          </strong>
          {results.items.map((item) => (
            <p key={item.title}>
              <strong>{item.title}</strong>
              <br />
              {item.text}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}
