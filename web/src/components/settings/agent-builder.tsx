import { KnowledgeTools } from "./knowledge-tools";
import { useState } from "react";
import type { AssistantInfo, KnowledgeItem } from "@/lib/types";

export const agents = {
  background: "Аналитик переписки",
  autofill: "Заполнение карточки",
  autotask: "Планировщик задач",
  knowledge: "База знаний центра",
  semantic: "Поиск по смыслу",
};

function Materials({ data }: { data: AssistantInfo }) {
  const [rows, setRows] = useState<KnowledgeItem[]>(data.knowledge ?? []);
  function change(index: number, fields: Partial<KnowledgeItem>) {
    setRows(rows.map((row, i) => (i === index ? { ...row, ...fields } : row)));
  }
  return (
    <>
      <input type="hidden" name="knowledge" value={JSON.stringify(rows)} />
      <details>
        <summary>Материалы центра · {rows.length} из 60</summary>
        <p className="small muted">
          Добавляйте только проверенные условия и цены без данных клиентов.
          Материал филиала заменяет общий с таким же заголовком. Найденные
          фрагменты передаются выбранной модели.
        </p>
        <KnowledgeTools data={data} rows={rows} onChange={setRows} />
        {rows.map((row, i) => (
          <fieldset key={i} className="auth-form" style={{ minWidth: 0 }}>
            <legend>Материал {i + 1}</legend>
            <label>
              Филиал
              <select
                value={row.branch_id}
                onChange={(e) => change(i, { branch_id: e.target.value })}
              >
                <option value="">Вся компания</option>
                {row.branch_id &&
                  !data.branches?.some((b) => b.id === row.branch_id) && (
                    <option value={row.branch_id}>Архивный филиал</option>
                  )}
                {data.branches?.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Заголовок
              <input
                required
                maxLength={100}
                value={row.title}
                placeholder="Стоимость проживания"
                onChange={(e) => change(i, { title: e.target.value })}
              />
            </label>
            <label>
              Условия и факты
              <textarea
                required
                rows={4}
                maxLength={1200}
                value={row.text}
                onChange={(e) => change(i, { text: e.target.value })}
              />
            </label>
            <button
              className="text-button"
              type="button"
              onClick={() => setRows(rows.filter((_, j) => j !== i))}
            >
              Убрать материал
            </button>
          </fieldset>
        ))}
        <button
          type="button"
          disabled={rows.length >= 60}
          className="button secondary"
          onClick={() =>
            setRows([...rows, { title: "", text: "", branch_id: "" }])
          }
        >
          Добавить материал
        </button>
      </details>
    </>
  );
}

export function AgentBuilder({ data }: { data: AssistantInfo }) {
  const price = data.budget.prices.background;
  const [active, setActive] = useState(
    Boolean(data.features.background && data.allowed.includes("background")),
  );
  function toggle(key: keyof typeof agents) {
    const allowed = data.allowed.includes(key);
    return (
      <label className="confirmation-check">
        <input
          type="checkbox"
          name={"feature_" + key}
          disabled={!allowed}
          defaultChecked={allowed && data.features[key]}
          onChange={
            key === "background"
              ? (e) => setActive(e.target.checked)
              : undefined
          }
        />
        {agents[key]}
        {!allowed && " · Недоступно по тарифу"}
      </label>
    );
  }
  return (
    <>
      {toggle("background")}
      <span className="small muted">
        Нужен включённый ассистент менеджера. Через 90 секунд после входящего
        сообщения аналитик предложит следующий шаг. Не чаще раза в 15 минут на
        обращение.{" "}
        {price != null && data.allowed.includes("background") && (
          <>Резерв до {price} кр. за разбор.</>
        )}{" "}
        Для внешней модели нужен оплаченный пакет.
      </span>
      <label>
        Авторазбор · кредитов в месяц
        <input
          type="number"
          name="limit_background"
          min={active ? 1 : 0}
          max={1000000}
          required
          defaultValue={data.feature_limits.background ?? 0}
        />
      </label>
      <p className="small muted">
        Следующие два действия работают только при авторазборе. Для режима
        подсказок оставьте оба выключенными. Дополнительных запросов к модели
        нет.
      </p>
      {toggle("autofill")}
      <span className="small muted">
        Только пустые поля зависимости и готовности при прямом подтверждении в
        сообщении самого клиента. Изменения можно отменить в карточке.
      </span>
      {toggle("autotask")}
      <span className="small muted">
        Напомнить менеджеру через 30 минут проверить следующий шаг, если нет
        открытой задачи и запланированного контакта.
      </span>
      {toggle("knowledge")}
      <span className="small muted">
        Локальный поиск для черновиков и разбора. До трёх материалов входят в
        объём оплачиваемого запроса. Ответ проверяет и отправляет менеджер.
      </span>
      {toggle("semantic")}
      <span className="small muted">
        {data.semantic_installed
          ? "Локальная модель E5. Работает вместе с базой знаний. При недоступности модели останется поиск по словам."
          : "Модель E5 на сервере не установлена. Доступен поиск по словам."}{" "}
        Импорт и поиск не расходуют кредиты.
      </span>
      <Materials data={data} />
    </>
  );
}
