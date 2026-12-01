"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useMutation } from "@/lib/use-mutation";
import { ErrorAlert } from "@/components/ui/feedback";
import { fields } from "@/components/ui/form";

export type DirectoryItem = {
  id: string;
  name: string;
  is_active: boolean;
  version: number;
};

/** Строка справочника: переименование, архив и восстановление. */
export function DirectoryRow({
  item,
  path,
  label,
  maxLength,
  onSaved,
}: {
  item: DirectoryItem;
  /** Адрес записи: `${path}`, `${path}/archive`, `${path}/restore`. */
  path: string;
  label: string;
  maxLength: number;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const { busy, error, run } = useMutation(() => {
    setEditing(false);
    onSaved();
  });
  const inputId = `directory-${item.id}`;
  return (
    <div className={`settings-row ${item.is_active ? "" : "archived"}`}>
      {editing ? (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            const data = fields(e.currentTarget);
            void run(() => api(path, { ...data, version: item.version }));
          }}
        >
          <label className="sr-only" htmlFor={inputId}>
            {label}
          </label>
          <input
            id={inputId}
            name="name"
            required
            maxLength={maxLength}
            defaultValue={item.name}
          />
          <button className="button primary" disabled={busy}>
            Сохранить
          </button>
          <button
            type="button"
            className="button secondary"
            onClick={() => setEditing(false)}
          >
            Отмена
          </button>
        </form>
      ) : (
        <>
          <strong>{item.name}</strong>
          {!item.is_active && <span className="subtle-pill">В архиве</span>}
          <div className="row-actions">
            {item.is_active && (
              <button className="text-button" onClick={() => setEditing(true)}>
                Переименовать
              </button>
            )}
            <button
              className="text-button"
              disabled={busy}
              onClick={() =>
                void run(() =>
                  api(`${path}/${item.is_active ? "archive" : "restore"}`, {}),
                )
              }
            >
              {item.is_active ? "В архив" : "Восстановить"}
            </button>
          </div>
        </>
      )}
      <ErrorAlert message={error} />
    </div>
  );
}
