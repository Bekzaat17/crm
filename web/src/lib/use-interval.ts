"use client";
import { useEffect, useRef } from "react";

/** Таймер с актуальным обработчиком; delay=null останавливает его.
 *
 * В скрытой вкладке тики пропускаются, а при возвращении на вкладку
 * обработчик вызывается сразу: сервер не опрашивается зря, а данные на
 * экране не устаревают. */
export function useInterval(callback: () => void, delay: number | null) {
  const saved = useRef(callback);
  useEffect(() => {
    saved.current = callback;
  }, [callback]);
  useEffect(() => {
    if (delay === null) return;
    const tick = () => {
      if (!document.hidden) saved.current();
    };
    const timer = setInterval(tick, delay);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [delay]);
}
