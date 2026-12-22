"use client";
import { useRef, useState } from "react";
import { QrCode } from "lucide-react";
import { api } from "@/lib/api";
import { useInterval } from "@/lib/use-interval";
import { useMutation } from "@/lib/use-mutation";
import type { ChannelAccount } from "@/lib/types";
import { ErrorAlert } from "@/components/ui/feedback";

function HistoryStatus({ account }: { account: ChannelAccount }) {
  const state = account.recovery || {};
  const when = (stamp: number) =>
    new Date(stamp * 1000).toLocaleString("ru-KZ", { timeZone: "Asia/Almaty" });
  return (
    <div className="small">
      <p>
        {state.through
          ? "Историю проверили по " + when(state.through) + " (Алматы)"
          : "Ожидаем первую сверку истории"}{" "}
        · Восстановлено сообщений {state.restored || 0}
      </p>
      {state.start && (
        <p>
          {state.applying ? "Сохраняем сообщения" : "Проверяем историю"} с{" "}
          {when(state.start)}
        </p>
      )}
      {state.error && <p className="danger-text">{state.error}</p>}
      {state.review && <p className="danger-text">{state.review}</p>}
    </div>
  );
}
type Session = {
  id: string;
  state: string;
  number?: string;
  qr?: string;
  error?: string;
};
type Props = {
  root: string;
  branches: { id: string; name: string }[];
  accounts: ChannelAccount[];
  reload: () => void;
};
export function WhatsAppPairing({ root, branches, accounts, reload }: Props) {
  const [branch, setBranch] = useState("");
  const [selected, setSelected] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState("");
  const locked = useRef(false);
  const { busy, run, error, setError } = useMutation();
  function refresh(id: string, action: "start" | "status" | "disconnect") {
    if (locked.current) return;
    if (
      action === "disconnect" &&
      !confirm(
        "Завершить подключение WhatsApp? Переписка в CRM сохранится. Для подключения потребуется новый QR-код.",
      )
    )
      return;
    locked.current = true;
    setNotice("");
    if (action !== "status") setSession(null);
    void run(async () => {
      if (!id) {
        const pair = await api<{ id: string }>(root + "/channels/waha", {
          branch_id: branch || branches[0]?.id,
        });
        id = pair.id;
        reload();
      }
      setSelected(id);
      const result = await api<Session>(root + "/channels/" + id + "/waha", {
        action,
      });
      if (result.state === "WORKING" || result.state === "CLOSED") {
        setSelected("");
        setSession(null);
        setNotice(
          result.state === "CLOSED"
            ? "Номер отключён."
            : "Подключён WhatsApp +" + result.number,
        );
        reload();
      } else setSession(result);
    }).then((ok) => {
      locked.current = false;
      if (!ok) setSession(null);
    });
  }
  useInterval(
    () => refresh(selected, "status"),
    selected && session && ["STARTING", "SCAN_QR_CODE"].includes(session.state)
      ? 5000
      : null,
  );
  return (
    <section className="sales-section">
      <h3>WhatsApp по QR-коду</h3>
      <p className="small muted">
        Используйте отдельный рабочий номер. Новые личные сообщения попадут в
        CRM. Для этого номера отключите синхронизацию в расширении. WAHA —
        неофициальное подключение, возможны разрывы связи и ограничения
        аккаунта.
      </p>
      {accounts.map((account) => (
        <div key={account.id} className="sales-section">
          <strong>
            {account.name} ·{" "}
            {account.is_active ? "Подключён" : "Требуется подключение"}
          </strong>
          {account.external_id && <HistoryStatus account={account} />}
          {account.is_active && (
            <label className="confirmation-check">
              <input
                type="checkbox"
                checked={account.auto_reply}
                disabled={busy}
                onChange={(e) => {
                  const enabled = e.target.checked;
                  void run(async () => {
                    await api(root + "/channels/" + account.id + "/waha", {
                      action: "auto",
                      enabled,
                    });
                    reload();
                  });
                }}
              />
              Отвечать только на первое приветствие · без ИИ
            </label>
          )}
          {account.last_error && (
            <span className="small muted">{account.last_error}</span>
          )}
          <div className="row-actions">
            <button
              className="text-button"
              disabled={busy || !!selected}
              onClick={() =>
                refresh(account.id, account.is_active ? "status" : "start")
              }
            >
              {account.is_active ? "Проверить связь" : "Продолжить подключение"}
            </button>
            <button
              className="text-button"
              disabled={busy}
              onClick={() => refresh(account.id, "disconnect")}
            >
              Отключить
            </button>
          </div>
        </div>
      ))}
      {!selected && (
        <div className="inline-form">
          {branches.length > 1 && (
            <label>
              Филиал для новых заявок
              <select
                value={branch || branches[0]?.id}
                onChange={(e) => setBranch(e.target.value)}
              >
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button
            className="button primary"
            disabled={busy || !branches.length}
            onClick={() => refresh("", "start")}
          >
            <QrCode size={16} />
            {busy ? "Подключаем…" : "Подключить WhatsApp"}
          </button>
        </div>
      )}
      {notice && (
        <div className="alert success" role="status">
          {notice}
        </div>
      )}
      <ErrorAlert message={error} />
      {selected && (
        <div className="sales-section">
          {session?.qr ? (
            <>
              <strong>Откройте WhatsApp на телефоне</strong>
              <p>
                Перейдите в «Связанные устройства» → «Привязать устройство» и
                наведите камеру на код. Код обновляется автоматически. Никому
                его не пересылайте.
              </p>
              <img
                src={session.qr}
                alt="QR-код подключения WhatsApp"
                style={{
                  width: 280,
                  maxWidth: "100%",
                  height: "auto",
                  background: "white",
                  padding: 12,
                  alignSelf: "center",
                }}
              />
            </>
          ) : (
            <p role="status">
              {session?.error ||
                (session?.state === "STARTING" || busy
                  ? "Готовим QR-код…"
                  : "Сессия недоступна. Попробуйте подключить заново.")}
            </p>
          )}
          <div className="row-actions">
            {!session?.qr && session?.state !== "STARTING" && (
              <button
                className="button secondary"
                disabled={busy}
                onClick={() => refresh(selected, "start")}
              >
                Повторить
              </button>
            )}
            <button
              className="text-button"
              disabled={busy}
              onClick={() => {
                setSession(null);
                setSelected("");
                setError("");
                reload();
              }}
            >
              Закрыть
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
