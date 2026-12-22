import type { Card, Options, Task } from "./crm-client.js";
import { CRM_URL } from "./config.js";
import {
  button,
  choose,
  date,
  details,
  el,
  field,
  form,
  group,
  input,
  iso,
  local,
  preferences,
  summary,
} from "./controls.js";
type Run = (
  action: string,
  data: Record<string, unknown>,
  message: string,
) => void;
function taskRow(t: Task, run: Run, restore = false) {
  const row = el("div", "", "task");
  const act = (action: string, msg: string) =>
    run(action, { task_id: t.id, task_version: t.version }, msg);
  row.append(
    el("strong", t.title),
    el(
      "small",
      t.kind_label + " · " + date(t.due_at),
      t.overdue ? "danger" : "",
    ),
  );
  if (t.aftercare)
    row.append(el("p", "Отметьте итог в разделе сопровождения CRM."));
  else if (restore)
    row.append(
      button("Восстановить", () => act("restore", "Задача восстановлена")),
    );
  else
    row.append(
      group(
        button("Выполнить", () => act("complete", "Задача выполнена")),
        button(
          "Отменить задачу",
          () => {
            if (confirm("Отменить задачу «" + t.title + "»?"))
              act("cancel", "Задача отменена");
          },
          "danger",
        ),
      ),
    );
  return row;
}
function newTask(run: Run, blocked: boolean) {
  const kind = choose("kind", [
    ["call", "Звонок"],
    ["consultation", "Консультация"],
    ["motivation", "Мотивация"],
    ["visit", "Выезд"],
    ["other", "Другое"],
  ]);
  if (blocked) kind.remove(0);
  const address = input("location", "", "text", false, 300),
    title = input("title");
  const location = field("Адрес выезда", address);
  kind.onchange = () => {
    address.required = kind.value === "visit";
    location.hidden = address.disabled = !address.required;
    title.required = kind.value === "other";
  };
  kind.dispatchEvent(new Event("change"));
  return details(
    "Добавить задачу",
    form(
      "Создать задачу",
      (d) => run("task", { ...d, due_at: iso(d.due_at) }, "Задача добавлена"),
      field("Вид задачи", kind),
      field("Что сделать", title),
      location,
      field("Срок", input("due_at", "", "datetime-local", true)),
    ),
  );
}
export function showAssistant(
  box: HTMLElement,
  card: Card,
  run: Run,
  verify: (id: string) => Promise<boolean>,
) {
  const previous = box.querySelector("textarea");
  box.replaceChildren();
  box.hidden = !Object.keys(card.assistant || {}).length;
  if (box.hidden) return;
  box.append(el("h3", "ИИ · текущий чат"));
  for (const kind of ["analysis", "draft"] as const) {
    const agent = card.assistant?.[kind];
    if (!agent) continue;
    const job = agent.run;
    const waiting = job && ["pending", "sending", "retry"].includes(job.status);
    const title = kind === "draft" ? "Черновик ответа" : "Разобрать чат";
    const start = button(
      waiting ? "Готовим…" : title + " · до " + agent.price + " кр.",
      () =>
        run(
          kind,
          { credits: agent.price, operation: crypto.randomUUID() },
          "Запрос принят",
        ),
    );
    start.disabled = !!waiting;
    box.append(start);
    if (job?.status === "failed")
      box.append(
        el("p", "Ошибка запроса. Проверьте списание в CRM.", "warning"),
      );
    if (job?.status !== "done") continue;
    for (const item of job.result.automatic ?? []) box.append(el("p", item));
    if (job.result.search_mode === "fallback")
      box.append(el("small", "Поиск по словам. Проверьте условия вручную."));
    if (job.result.sources?.length)
      box.append(
        el("p", "Материалы центра · " + job.result.sources.join(", ")),
      );
    if (job.result.summary) box.append(el("p", job.result.summary));
    if (job.result.next_step) box.append(el("strong", job.result.next_step));
    if (job.result.handoff)
      box.append(
        el("p", "Нужен ответ сотрудника. Проверьте переписку.", "warning"),
      );
    if (job.result.draft) {
      const draft =
        previous?.dataset.run === job.id ? previous : el("textarea");
      if (!draft.dataset.run) {
        draft.dataset.run = job.id;
        draft.value = job.result.draft;
      }
      draft.rows = 5;
      draft.setAttribute("aria-label", "Черновик ответа");
      const copy = button("Скопировать ответ", async () => {
        if (!(await verify(job.id).catch(() => false))) {
          draft.value = "";
          draft.disabled = true;
          copy.disabled = true;
          copy.textContent = "Обновите чат и проверьте актуальность ответа";
          return;
        }
        try {
          await navigator.clipboard.writeText(draft.value);
          copy.textContent = "Скопировано";
        } catch {
          draft.focus();
          draft.select();
          copy.textContent = "Скопируйте выделенный текст";
        }
      });
      box.append(
        draft,
        copy,
        el("small", "Проверьте текст и отправьте вручную."),
      );
    }
  }
}

export function renderCard(
  root: HTMLElement,
  card: Card,
  options: Options,
  run: Run,
  verify: (id: string) => Promise<boolean>,
) {
  const l = card.lead;
  const info = el("section");
  const link = el("a", "Открыть в CRM", "link");
  link.href = CRM_URL + "/c/" + options.company_id + "/leads/" + l.id;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  info.append(
    group(el("span", l.stage_label, "pill"), link),
    el("h2", l.client_name),
    el("p", l.title + " · " + l.assignee_name),
  );
  if (l.stage_kind !== "open" && l.awaiting_reply_since)
    info.append(
      button("Создать повторное обращение", () => {
        if (
          confirm(
            "Перенести этот чат с историей в новое обращение? Прежний результат останется в архиве.",
          )
        )
          run("repeat", {}, "Повторное обращение создано");
      }),
    );
  if (l.stage_kind === "admitted") {
    link.textContent = "Оформить поступление";
    link.href += "#admission";
    info.append(
      el(
        "p",
        "Проверьте данные резидента и СОЗА в CRM. Передачу подтверждает сотрудник с правом отправки.",
      ),
    );
  }
  if (l.urgent) info.append(el("strong", "Срочно", "danger"));
  if (l.caller_name)
    info.append(el("strong", l.caller_name + " · " + l.caller_relationship));
  info.append(
    el("p", summary(l), l.contact_target === "none" ? "warning" : ""),
  );
  if (card.warning) info.append(el("p", card.warning, "warning"));
  if (l.awaiting_reply_since)
    info.append(
      el("p", "Ждёт ответа с " + date(l.awaiting_reply_since), "warning"),
    );
  if (l.waiting_branch_name)
    info.append(el("strong", "Ждут место · " + l.waiting_branch_name));
  if (l.next_contact_at && l.stage_kind === "open")
    info.append(
      el(
        "strong",
        (l.deferred_until ? "Возврат · " : "Связаться · ") +
          date(l.next_contact_at),
      ),
    );
  const stage = choose(
    "stage",
    options.stages.map((s) => [s.id, s.name]),
    l.stage,
  );
  if (!options.stages.some((s) => s.id === l.stage)) {
    stage.add(new Option(l.stage_label + " (архив)", l.stage, true, true));
  }
  const queue = choose(
    "queue",
    [
      ["open", "В работе"],
      ["waiting", "Ожидание места"],
      ["deferred", "Отложить до даты"],
    ],
    l.deferred_until ? "deferred" : l.waiting_branch_id ? "waiting" : "open",
  );
  const when = input(
    "next_contact_at",
    local(l.next_contact_at),
    "datetime-local",
  );
  const branch = choose(
    "waiting_branch_id",
    options.branches.map((b) => [b.id, b.name]),
    l.waiting_branch_id || l.branch_id,
  );
  if (
    l.waiting_branch_id &&
    !options.branches.some((b) => b.id === l.waiting_branch_id)
  ) {
    branch.add(new Option("Выберите действующий филиал", "", true, true));
  }
  const reason = input("refusal_reason", l.refusal_reason, "text", false, 500);
  const stageKind = () =>
    options.stages.find((s) => s.id === stage.value)?.kind ?? l.stage_kind;
  const refresh = () => {
    const open = stageKind() === "open";
    for (const [control, show] of [
      [queue, open],
      [when, open],
      [branch, open && queue.value === "waiting"],
      [reason, stageKind() === "refused"],
    ] as const) {
      control.parentElement!.hidden = control.disabled = !show;
    }
    reason.required = !reason.disabled;
    branch.required = !branch.disabled;
    when.required = open && queue.value === "deferred";
    when.parentElement!.firstChild!.textContent = when.required
      ? "Вернуть в работу"
      : "Следующий контакт";
  };
  const edit = form(
    "Сохранить",
    (d) => {
      if (
        stage.value !== l.stage &&
        stageKind() !== "open" &&
        !confirm(
          "Переместить в архив? Этап «" +
            stage.selectedOptions[0].text +
            "». Передача в центр выполняется отдельно.",
        )
      )
        return;
      if (d.next_contact_at !== undefined)
        d.next_contact_at = iso(d.next_contact_at);
      run("edit", d, "Обращение сохранено");
    },
    field("Этап", stage),
    field("Список", queue),
    field("Филиал ожидания", branch),
    field("Следующий контакт", when),
    field("Причина отказа", reason),
  );
  stage.onchange = queue.onchange = refresh;
  refresh();
  info.append(edit);
  root.append(info);
  const ai = el("section");
  ai.id = "assistant";
  root.append(ai);
  showAssistant(ai, card, run, verify);
  const actions = el("section");
  actions.append(
    details(
      "Условия связи",
      form(
        "Сохранить условия",
        (d) => run("edit", d, "Условия сохранены"),
        ...preferences(l).fields,
      ),
    ),
  );
  if (
    l.contact_target !== "none" &&
    l.stage_kind === "open" &&
    (l.contact_target !== "caller" || l.caller_name)
  ) {
    const outcome = choose("outcome", [
      ["reached", "Дозвонились"],
      ["no_answer", "Не ответили · через 30 мин"],
      ["busy", "Занято · через 15 мин"],
      ["wrong_number", "Неверный номер"],
    ]);
    actions.append(
      details(
        "Итог звонка",
        form(
          "Записать звонок",
          (d) =>
            run(
              "call",
              { ...d, next_contact_at: iso(d.next_contact_at) },
              "Итог записан",
            ),
          field("Результат", outcome),
          field(
            "Перезвонить в другое время",
            input("next_contact_at", "", "datetime-local"),
          ),
          field("Заметка", input("note", "", "text", false, 1000)),
        ),
      ),
    );
  }
  const note = el("textarea");
  note.name = "text";
  note.required = true;
  note.maxLength = 5000;
  actions.append(
    details(
      "Комментарий",
      form(
        "Добавить комментарий",
        (d) => run("comment", d, "Комментарий сохранён"),
        field("Заметка для команды", note),
      ),
    ),
    newTask(run, l.contact_target === "none"),
  );
  if (card.total)
    actions.append(
      el("h3", "Открытые задачи · " + card.total),
      ...card.tasks.map((t) => taskRow(t, run)),
    );
  if (card.total > 5)
    actions.append(el("p", "Показаны 5 ближайших. Остальные доступны в CRM."));
  if (card.cancelled.length)
    actions.append(
      details(
        "Недавно отменённые",
        ...card.cancelled.map((t) => taskRow(t, run, true)),
      ),
    );
  root.append(actions);
}
