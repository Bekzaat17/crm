"use client";
import { type RefObject, useEffect, useRef } from "react";

/** Закрыть всплывающую панель по клику вне её или по Escape. */
export function useDismiss(
  ref: RefObject<HTMLElement | null>,
  onDismiss: () => void,
) {
  const saved = useRef(onDismiss);
  useEffect(() => {
    saved.current = onDismiss;
  }, [onDismiss]);
  useEffect(() => {
    const outside = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) saved.current();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") saved.current();
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [ref]);
}
