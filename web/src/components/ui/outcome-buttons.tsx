"use client";

export type OutcomeOption<T extends string> = {
  value: T;
  label: string;
  /** Основное действие выделяется цветом. */
  primary?: boolean;
  /** Вопрос перед необратимым итогом. */
  confirm?: string;
};

/** Итог одним нажатием: звонок, контакт сопровождения. */
export function OutcomeButtons<T extends string>({
  label,
  options,
  disabled,
  onPick,
}: {
  label: string;
  options: OutcomeOption<T>[];
  disabled: boolean;
  onPick: (value: T) => void;
}) {
  return (
    <div className="outcome-buttons" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          className={`button ${option.primary ? "primary" : "secondary"}`}
          disabled={disabled}
          onClick={() =>
            (!option.confirm || window.confirm(option.confirm)) &&
            onPick(option.value)
          }
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
