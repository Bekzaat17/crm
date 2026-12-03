import type { LeadRecord } from "./types";

/** Кто обратился: родственник с указанием, кем приходится, или сам клиент. */
export const callerLabel = (
  lead: Pick<LeadRecord, "caller_name" | "caller_relationship" | "client_name">,
) =>
  lead.caller_name
    ? `${lead.caller_relationship}: ${lead.caller_name}`
    : lead.client_name;
