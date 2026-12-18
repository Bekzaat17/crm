"use client";
import { useState } from "react";
import type { LeadRecord, ClientRecord } from "@/lib/types";
import { todayInput } from "@/lib/format";
import { fields } from "@/components/ui/form";

export type Center = {
  id: string;
  name: string;
  domain: string;
  version: number;
  dependency_types: { name: string; code: string }[] | null;
};
export type Draft = {
  date: string;
  client_version: number;
  resident_note: string;
  family_note: string;
  city: string;
  relatives: { name: string; phone: string }[];
};

function Dependencies({ center, lead }: { center: Center; lead: LeadRecord }) {
  const catalog = center.dependency_types || [];
  const [query, setQuery] = useState("");
  const exact = catalog.filter(
    (t) =>
      t.name.toLowerCase() === lead.addiction_label.toLowerCase() ||
      (lead.addiction === "alcohol" &&
        t.code === "F10" &&
        t.name.toLowerCase().includes("алкогол")) ||
      (lead.addiction === "gambling" &&
        ["игровая зависимость", "лудомания"].includes(t.name.toLowerCase())),
  );
  const [selected, setSelected] = useState<string[]>(
    exact.length === 1 ? [exact[0].code] : [],
  );
  const [clarify, setClarify] = useState(false);
  const matches = catalog.filter(
    (t) =>
      !selected.includes(t.code) &&
      (t.code + " " + t.name)
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  return (
    <div className="auth-form">
      <strong>Виды зависимости</strong>
      <p className="small muted">
        В CRM — {lead.addiction_label || "не указано"}. Проверьте выбор по
        справочнику центра. Можно указать несколько видов.
      </p>
      {selected.map((code) => (
        <label className="confirmation-check" key={code}>
          <input
            type="checkbox"
            name="dependency"
            value={code}
            checked
            onChange={() => setSelected(selected.filter((s) => s !== code))}
          />
          {code} · {catalog.find((t) => t.code === code)?.name}
        </label>
      ))}
      {catalog.length > selected.length && !clarify && (
        <>
          {catalog.length > 10 && (
            <label>
              Поиск по справочнику
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
          )}
          <label>
            Добавить вид зависимости
            <select
              value=""
              required={!selected.length}
              onChange={(e) => {
                setSelected([...selected, e.target.value]);
                setQuery("");
              }}
            >
              <option value="" disabled>
                {matches.length ? "Выберите из списка" : "Нет совпадений"}
              </option>
              {matches.map((t) => (
                <option key={t.code} value={t.code}>
                  {t.code} · {t.name}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      {!catalog.length && <p>В центре нет активных видов зависимости.</p>}
      {!selected.length && (
        <label className="confirmation-check">
          <input
            type="checkbox"
            name="clarify"
            checked={clarify}
            required={!catalog.length}
            onChange={(e) => setClarify(e.target.checked)}
          />
          Уточнить в центре, оставить поле пустым
        </label>
      )}
    </div>
  );
}

export function AdmissionForm({
  lead,
  client,
  centers,
  draft,
  busy,
  submit,
}: {
  lead: LeadRecord;
  client: ClientRecord;
  centers: Center[];
  draft: Draft;
  busy: boolean;
  submit: (data: Record<string, unknown>) => void;
}) {
  const [choice, setChoice] = useState(
    centers.length === 1 ? centers[0].id : "",
  );
  const center = centers.find((c) => c.id === choice);
  const [note, setNote] = useState(draft.resident_note);
  const parts =
    client.name === "Пациент (уточнить имя)"
      ? []
      : client.name.trim().split(/\s+/);
  const [last, first, ...middle] = parts.length === 1 ? ["", parts[0]] : parts;
  const relatives = draft.relatives;
  if (client.version !== draft.client_version)
    return (
      <p role="alert">
        Карточка изменилась. Обновите страницу перед передачей.
      </p>
    );
  return (
    <form
      className="auth-form sales-section"
      onSubmit={(event) => {
        event.preventDefault();
        if (!center?.dependency_types) return;
        const data = fields(event.currentTarget);
        const dependency_codes = new FormData(event.currentTarget).getAll(
          "dependency",
        );
        submit({
          ...data,
          dependency_codes,
          clarify: data.clarify === "on",
          confirmed: data.confirmed === "on",
          version: lead.version,
          client_version: client.version,
          center_version: center.version,
        });
      }}
    >
      {!centers.length ? (
        <p role="status">
          Предпросмотр. Нет проверенного центра. Подключите его в настройках
          компании, затем обновите страницу. Изменения этой формы пока не
          сохраняются.
        </p>
      ) : (
        <label>
          Куда поступил резидент
          <select
            name="center_id"
            required
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
          >
            <option value="">Выберите центр</option>
            {centers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} · {c.domain}
              </option>
            ))}
          </select>
        </label>
      )}
      <h3>Карточка резидента</h3>
      <p className="small muted">
        В CRM — {client.name}. Проверьте порядок фамилии и имени.
      </p>
      <div className="form-grid">
        <label>
          Фамилия
          <input
            name="last_name"
            required
            maxLength={100}
            defaultValue={last}
          />
        </label>
        <label>
          Имя
          <input
            name="first_name"
            required
            maxLength={100}
            defaultValue={first}
          />
        </label>
        <label>
          Отчество
          <input
            name="middle_name"
            maxLength={100}
            defaultValue={middle.join(" ")}
          />
        </label>
        <label>
          Дата поступления
          <input
            name="date_of_admission"
            type="date"
            required
            min={client.date_of_birth || undefined}
            max={todayInput()}
            defaultValue={draft.date}
          />
        </label>
      </div>
      <p>Дата рождения: {client.date_of_birth || "не указана"}</p>
      {!center && (
        <p>
          Зависимость в CRM: {lead.addiction_label || "уточнить"}. Справочник
          появится после выбора центра.
        </p>
      )}
      {center &&
        (center.dependency_types ? (
          <Dependencies key={center.id} center={center} lead={lead} />
        ) : (
          <p role="alert">
            Попросите администратора обновить RehubPro и повторно проверить
            подключение центра в настройках.
          </p>
        ))}
      <label>
        Заметки резидента
        <textarea
          rows={4}
          name="resident_note"
          value={note}
          maxLength={16000}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <h3>Карточка СОЗА</h3>
      <div className="admission-preview">
        {relatives.length === 0 && (
          <p>
            Родственники не указаны. Карточка СОЗА будет создана без телефонов.
          </p>
        )}
        <p>Город: {draft.city || "не указан"}</p>
        {relatives.map((c, i) => (
          <p key={i}>
            {i + 1}. {c.name} · {c.phone || "без телефона"}
          </p>
        ))}
        {(client.contacts?.length || 0) > 3 && (
          <p>
            В СОЗА есть место для трёх контактов. Остальные останутся в CRM.
          </p>
        )}
      </div>
      <label>
        Примечание СОЗА
        <textarea
          name="family_note"
          rows={4}
          maxLength={5000}
          defaultValue={draft.family_note}
        />
      </label>
      <p className="small muted">
        Переписка и вложения не передаются. Новые номера не подключаются к
        рассылкам.
      </p>
      {center?.dependency_types && (
        <label key={"confirm-" + center.id} className="confirmation-check">
          <input type="checkbox" name="confirmed" required />
          Подтверждаю поступление, данные обеих карточек и передачу в «
          {center.name}» ({center.domain}).
        </label>
      )}
      <button
        className="button primary"
        disabled={busy || !center?.dependency_types}
      >
        Создать резидента и СОЗА
      </button>
    </form>
  );
}
