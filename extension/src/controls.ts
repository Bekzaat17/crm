import type { Lead } from "./crm-client.js";
export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  text = "",
  className = "",
) {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}
export function group(...children: HTMLElement[]) {
  const box = el("div", "", "row");
  box.append(...children);
  return box;
}
export function details(title: string, ...children: HTMLElement[]) {
  const box = el("details"),
    content = el("div");
  content.append(...children);
  box.append(el("summary", title), content);
  return box;
}
export function button(label: string, click: () => void, style = "") {
  const b = el("button", label, style);
  b.type = "button";
  b.onclick = click;
  return b;
}
export function field(label: string, input: HTMLElement) {
  const l = el("label", label);
  l.append(input);
  return l;
}
export function input(
  name: string,
  value = "",
  type = "text",
  required = false,
  max = 240,
) {
  const i = el("input");
  Object.assign(i, { type, name, value, required, maxLength: max });
  return i;
}
export function choose(name: string, items: string[][], value = "") {
  const s = el("select");
  s.name = name;
  for (const [id, label] of items) s.add(new Option(label, id));
  if (items.some(([id]) => id === value)) s.value = value;
  return s;
}
export function form(
  label: string,
  submit: (data: Record<string, string>) => void,
  ...children: HTMLElement[]
) {
  const f = el("form");
  f.append(...children, el("button", label, "primary"));
  f.onsubmit = (e) => {
    e.preventDefault();
    submit(Object.fromEntries(new FormData(f)) as Record<string, string>);
  };
  return f;
}
export const iso = (s: string) => (s ? new Date(s).toISOString() : "");
export function local(s: string) {
  if (!s) return "";
  const d = new Date(s);
  return new Date(+d - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
export const date = (s: string) =>
  new Date(s).toLocaleString("ru", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
const targets = [
  ["", "Уточнить адресата"],
  ["patient", "Только пациент"],
  ["caller", "Только тот, кто обратился"],
  ["none", "Не связываться"],
];
const channels = [
  ["", "Уточнить канал"],
  ["call", "Звонок"],
  ["whatsapp", "WhatsApp"],
  ["telegram", "Telegram"],
];
const languages = [
  ["", "Уточнить язык"],
  ["kk", "Қазақша"],
  ["ru", "Русский"],
];
export function preferences(lead?: Lead) {
  const target = choose("contact_target", targets, lead?.contact_target);
  function caller(allowed: boolean) {
    target.options[2].disabled = !allowed;
    if (!allowed && target.value === "caller") target.value = "none";
  }
  caller(!!lead?.caller_name || lead?.contact_target === "caller");
  const hours = input("contact_hours", lead?.contact_hours, "text", false, 80);
  hours.placeholder = "Например, после 18:00";
  const fields = [
    field("С кем можно связаться", target),
    group(
      field("Язык", choose("language", languages, lead?.language)),
      field(
        "Канал",
        choose("preferred_channel", channels, lead?.preferred_channel),
      ),
    ),
    field("Удобное время по Казахстану", hours),
  ];
  return { fields, caller };
}
export function summary(l: Lead) {
  const label = (items: string[][], value: string) =>
    items.find(([id]) => id === value)?.[1];
  return [
    l.contact_target === "caller"
      ? l.caller_name
        ? "Только " + l.caller_name
        : "Уточните контакт"
      : label(targets, l.contact_target),
    l.language && label(languages, l.language),
    l.preferred_channel && label(channels, l.preferred_channel),
    l.contact_hours,
  ]
    .filter(Boolean)
    .join(" · ");
}
