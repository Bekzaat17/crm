// Время показывается в часовом поясе браузера — так же, как в полях ввода
// datetime-local, чтобы срок в списке и в форме совпадали.
const shortFormat = new Intl.DateTimeFormat("ru", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const fullFormat = new Intl.DateTimeFormat("ru", {
  dateStyle: "medium",
  timeStyle: "short",
});

const dayFormat = new Intl.DateTimeFormat("ru", {
  weekday: "long",
  day: "numeric",
  month: "long",
});

/** День для заголовка группы: «понедельник, 7 декабря». */
export const formatDay = (value: string) => dayFormat.format(new Date(value));

/** Короткая дата и время: «13 нояб., 10:00». */
export const formatShort = (value: string) =>
  shortFormat.format(new Date(value));

/** Полная дата и время. */
export const formatDateTime = (value: string) =>
  fullFormat.format(new Date(value));

/** ISO-время сервера → значение поля datetime-local в часовом поясе браузера. */
export function toLocalInput(value: string) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}

/** Значение datetime-local → ISO с часовым поясом; пустое поле → "". */
export const fromLocalInput = (value: FormDataEntryValue | null | undefined) =>
  value ? new Date(String(value)).toISOString() : "";

const dateFormat = new Intl.DateTimeFormat("ru", {
  day: "numeric",
  month: "long",
  year: "numeric",
});

/** Дата ГГГГ-ММ-ДД без сдвига часового пояса. */
export function parseDay(value: string) {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d);
}

/** Дата → ГГГГ-ММ-ДД в часовом поясе браузера. */
export const toDay = (date: Date) => date.toLocaleDateString("en-CA");

/** Дата ГГГГ-ММ-ДД без сдвига часового пояса: «7 декабря 2026 г.». */
export const formatDate = (value: string) => dateFormat.format(parseDay(value));

/** Сегодняшняя дата, например для атрибута max у полей type="date". */
export const todayInput = () => toDay(new Date());

export const isPast = (value: string) => Date.parse(value) < Date.now();

/** Сколько прошло с момента: «12 мин», «3 ч 5 мин», «2 дн». */
export function formatElapsed(value: string, now = Date.now()) {
  const minutes = Math.max(0, Math.floor((now - Date.parse(value)) / 60000));
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24)
    return minutes % 60 ? `${hours} ч ${minutes % 60} мин` : `${hours} ч`;
  return `${Math.floor(hours / 24)} дн`;
}
