"use client";
import type { Branch, Member } from "@/lib/types";

/** Филиал сотрудника: заявки филиала распределяются его сотрудникам. */
export function MemberBranch({
  member,
  branches,
  busy,
  onChange,
}: {
  member: Member;
  branches: Branch[];
  busy: boolean;
  onChange: (branchId: string | null) => void;
}) {
  const archived =
    member.branch_id && !branches.some((b) => b.id === member.branch_id);
  if (!member.is_active)
    return (
      <>
        {branches.find((b) => b.id === member.branch_id)?.name || "Все филиалы"}
      </>
    );
  return (
    <select
      aria-label={`Филиал сотрудника ${member.name}`}
      value={member.branch_id || ""}
      disabled={busy}
      onChange={(e) => onChange(e.target.value || null)}
    >
      <option value="">Все филиалы</option>
      {archived && <option value={member.branch_id!}>Филиал в архиве</option>}
      {branches.map((b) => (
        <option key={b.id} value={b.id}>
          {b.name}
        </option>
      ))}
    </select>
  );
}
