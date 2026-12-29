import type { LeadRecord } from "@/lib/types";

type Context = Pick<LeadRecord, "is_repeat" | "relapse">;
export function LeadTags({ lead }: { lead: LeadRecord }) {
  const showRepeat = lead.is_repeat && lead.title !== "Повторное обращение";
  if (!showRepeat && !lead.relapse) return null;
  return (
    <span className="inquiry-tags">
      {showRepeat && <span className="subtle-pill">Повторное</span>}
      {lead.relapse && <span className="subtle-pill">После срыва</span>}
    </span>
  );
}

export function InquiryContext({
  lead,
  repeat = false,
}: {
  lead?: Context;
  repeat?: boolean;
}) {
  return (
    <div className="inquiry-context">
      <label className="confirmation-check">
        <input
          type="checkbox"
          name="is_repeat"
          defaultChecked={lead?.is_repeat ?? repeat}
        />
        Уже обращался
      </label>
      <label className="confirmation-check">
        <input
          type="checkbox"
          name="relapse"
          defaultChecked={lead?.relapse ?? false}
        />
        После срыва
      </label>
    </div>
  );
}
