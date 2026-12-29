"use client";
import { LeadTags } from "@/components/sales/lead-tags";
import Link from "next/link";
import { contactPhone } from "@/components/intake/contact-preferences";
import { Phone } from "lucide-react";
import type { LeadRecord, Stage } from "@/lib/types";
import { formatShort, isPast } from "@/lib/format";

export function LeadCard({
  lead,
  href,
  pending,
  stages,
  onMove,
  disabled,
}: {
  lead: LeadRecord;
  href: string;
  pending: boolean;
  stages: Stage[];
  onMove: (stage: Stage) => void;
  disabled: boolean;
}) {
  return (
    <article
      className={`lead-card ${pending ? "lead-card-pending" : ""} ${
        lead.urgent ? "lead-card-urgent" : ""
      }`}
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData("text/lead-id", lead.id);
        event.dataTransfer.effectAllowed = "move";
      }}
    >
      <Link href={href} draggable={false} className="lead-card-link">
        <span className="lead-tags">
          <LeadTags lead={lead} />
          {lead.urgent && <span className="urgent-pill">Срочно</span>}
          <span className="lead-source">
            {lead.source || "Источник не указан"}
          </span>
          {lead.language && (
            <span className="subtle-pill">
              {lead.language === "kk" ? "Қазақша" : "Русский"}
            </span>
          )}
          {lead.contact_target === "none" && (
            <span className="urgent-pill">Не связываться</span>
          )}
        </span>
        <strong>{lead.title}</strong>
        <span>
          {lead.client_name}
          {lead.caller_name &&
            ` · обращается ${lead.caller_relationship.toLowerCase()}`}
        </span>
        {contactPhone(lead) && (
          <span className="lead-phone">
            <Phone size={12} />
            {contactPhone(lead)}
          </span>
        )}
        <footer>
          <span>{lead.assignee_name}</span>
          {lead.next_contact_at && (
            <time className={isPast(lead.next_contact_at) ? "overdue" : ""}>
              {formatShort(lead.next_contact_at)}
            </time>
          )}
        </footer>
      </Link>
      <select
        aria-label={`Сменить этап для ${lead.client_name}`}
        value=""
        disabled={disabled}
        onChange={(event) => {
          const target = stages.find((s) => s.id === event.target.value);
          if (target) onMove(target);
        }}
      >
        <option value="" disabled>
          Сменить этап
        </option>
        {stages
          .filter((s) => s.id !== lead.stage)
          .map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
      </select>
    </article>
  );
}
