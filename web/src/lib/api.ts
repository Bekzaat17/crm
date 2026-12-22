import { rememberReturnPath } from "./return-path";

export type Company = {
  id: string;
  name: string;
  role: string;
  role_label: string;
};
export type User = {
  id: string;
  name: string;
  email: string;
  is_platform_admin: boolean;
};
export type Session = {
  user: User | null;
  organizations: Company[];
  csrf_token: string;
};
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

let csrfToken = "";

/** Запросы, для которых 401 — ожидаемый ответ, а не истёкшая сессия. */
const PUBLIC = ["auth/", "invitations/"];

/** Сессия истекла посреди работы: вернуть пользователя сюда после входа. */
function redirectToLogin() {
  if (typeof window === "undefined" || window.location.pathname === "/login")
    return;
  rememberReturnPath(window.location.pathname + window.location.search);
  window.location.assign("/login");
}

async function send<T>(
  path: string,
  method: "GET" | "POST",
  body?: BodyInit,
  contentType?: string,
): Promise<T> {
  if (method === "POST" && !csrfToken) await api<Session>("auth/session");
  const headers: Record<string, string> = {};
  if (method === "POST") headers["X-CSRFToken"] = csrfToken;
  // Для FormData тип и границу частей выставляет сам браузер.
  if (contentType) headers["Content-Type"] = contentType;
  let response: Response;
  try {
    const [pathname, query] = path.split("?");
    response = await fetch(`/api/${pathname}/${query ? `?${query}` : ""}`, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers,
      body,
    });
  } catch {
    throw new ApiError(
      "Сервер недоступен. Проверьте подключение и попробуйте ещё раз.",
      0,
    );
  }
  const result = await response.json().catch(() => {
    throw new ApiError("Ответ не получен. Повторите запрос.", 502);
  });
  if (result.csrf_token) csrfToken = result.csrf_token;
  if (response.status === 401 && !PUBLIC.some((p) => path.startsWith(p)))
    redirectToLogin();
  if (!response.ok)
    throw new ApiError(
      result.error || "Не удалось выполнить действие.",
      response.status,
    );
  return result as T;
}

/** GET без данных, POST с JSON-телом. */
export function api<T>(path: string, data?: Record<string, unknown>) {
  if (typeof data?.operation === "string") {
    return paidRequest(
      path + ":" + String(data.kind ?? ""),
      data.operation,
      (operation) =>
        send<T>(
          path,
          "POST",
          JSON.stringify({ ...data, operation }),
          "application/json",
        ),
    );
  }
  return data === undefined
    ? send<T>(path, "GET")
    : send<T>(path, "POST", JSON.stringify(data), "application/json");
}

/** Загрузка файла: POST multipart/form-data. */
export function upload<T>(path: string, form: FormData) {
  const key = form.get("operation");
  if (typeof key === "string")
    return paidRequest(path, key, (operation) => {
      form.set("operation", operation);
      return send<T>(path, "POST", form);
    });
  return send<T>(path, "POST", form);
}

export function errorMessage(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Не удалось выполнить действие.";
}

// Не сохраняем сообщения и файлы. При потере ответа повтор использует тот же UUID.
async function paidRequest<T>(
  scope: string,
  proposed: string,
  sendOnce: (id: string) => Promise<T>,
) {
  const key = "crm:ai:" + scope;
  const id = sessionStorage.getItem(key) || proposed;
  sessionStorage.setItem(key, id);
  try {
    const result = await sendOnce(id);
    sessionStorage.removeItem(key);
    return result;
  } catch (e) {
    if (
      e instanceof ApiError &&
      e.status >= 400 &&
      e.status < 500 &&
      e.status !== 408
    )
      sessionStorage.removeItem(key);
    throw e;
  }
}
