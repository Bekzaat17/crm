"use client";
import { useState } from "react";
import type { Task, TaskKind, TaskKindInfo } from "@/lib/types";

type Details = Pick<Task, "kind" | "title" | "location" | "team">;

/** Вид задачи, что сделать и — для выезда — адрес и кто едет. */
export function TaskDetailFields({
  kinds,
  task,
}: {
  kinds: TaskKindInfo[];
  task?: Details;
}) {
  const [kind, setKind] = useState<TaskKind>(
    task?.kind || kinds[0]?.value || "call",
  );
  const info = kinds.find((k) => k.value === kind);
  return (
    <>
      <div className="form-grid">
        <label>
          Вид
          <select
            name="kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as TaskKind)}
          >
            {kinds.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Что нужно сделать
          <input
            name="title"
            maxLength={240}
            required={!info?.default_title}
            defaultValue={task?.title}
            placeholder={info?.default_title || "Например, отправить договор"}
          />
        </label>
      </div>
      {info?.needs_location && (
        <div className="form-grid">
          <label>
            Адрес
            <input
              name="location"
              required
              maxLength={300}
              defaultValue={task?.location}
              placeholder="Город, улица, дом"
            />
          </label>
          <label>
            Кто едет
            <input
              name="team"
              maxLength={300}
              defaultValue={task?.team}
              placeholder="Мотиватор, водитель, санитар"
            />
          </label>
        </div>
      )}
    </>
  );
}
