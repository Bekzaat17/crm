"use client";
import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Bell } from "lucide-react";
import { api } from "@/lib/api";
import { formatShort } from "@/lib/format";
import type { AppNotification } from "@/lib/types";
import { useDismiss } from "@/lib/use-dismiss";
import { useResource } from "@/lib/use-resource";
import { useCompany } from "./company-context";

type Feed = { items: AppNotification[]; unread: number };

/** Центр уведомлений: то же, что уходит в почту, Telegram и браузер. */
export function NotificationBell() {
  const { root } = useCompany();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  // Закрытый колокольчик опрашивает только счётчик; список — при открытии.
  const counter = useResource<Feed>(`${root}/notifications/feed?items=0`, {
    refreshMs: 60000,
  });
  const feed = useResource<Feed>(open ? `${root}/notifications/feed` : null);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, () => setOpen(false));
  const markRead = (body: Record<string, unknown>) =>
    api(`${root}/notifications/feed/read`, body)
      .then(() => {
        counter.reload();
        feed.reload();
      })
      .catch(() => undefined);
  const unread = counter.data?.unread || 0;
  return (
    <div className="notification-bell" ref={box}>
      <button
        className="icon-button"
        aria-label={`Уведомления${unread ? `: непрочитанных ${unread}` : ""}`}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Bell size={19} />
        {unread > 0 && <span className="bell-count">{unread}</span>}
      </button>
      {open && (
        <div className="notification-panel">
          <header>
            <strong>Уведомления</strong>
            {unread > 0 && (
              <button
                className="text-button"
                onClick={() => void markRead({ all: true })}
              >
                Прочитать все
              </button>
            )}
          </header>
          {feed.data?.items.length ? (
            <ul>
              {feed.data.items.map((item) => (
                <li key={item.id} className={item.read ? "" : "unread"}>
                  <button
                    onClick={() => {
                      if (!item.read) void markRead({ ids: [item.id] });
                      setOpen(false);
                      if (item.url) router.push(item.url);
                    }}
                  >
                    <span>{item.text}</span>
                    <time className="small muted">
                      {formatShort(item.created_at)}
                    </time>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="small muted">Уведомлений пока нет.</p>
          )}
        </div>
      )}
    </div>
  );
}
