export type Perm =
  | "manage_team"
  | "manage_roles"
  | "manage_branches"
  | "manage_pipeline"
  | "manage_centers"
  | "manage_intake"
  | "manage_ai"
  | "manage_automation"
  | "view_audit"
  | "view_all_leads"
  | "assign_leads"
  | "send_admissions"
  | "transfer_ownership";

export type Role = "owner" | "admin" | "lead" | "manager";

export const ROLE_LABELS: Record<Role, string> = {
  owner: "Владелец",
  admin: "Администратор",
  lead: "Руководитель",
  manager: "Менеджер",
};

export type Branch = {
  id: string;
  name: string;
  is_active: boolean;
  version: number;
};

export type Organization = {
  id: string;
  name: string;
  role: Role;
  role_label: string;
  permissions: Perm[];
  assignable_roles: Role[];
  branches: Branch[];
  member_count: number;
  created_at: string;
};

export type StageKind = "open" | "admitted" | "refused";

export type Stage = {
  id: string;
  name: string;
  kind: StageKind;
  kind_label: string;
  color: string;
  position: number;
  is_active: boolean;
  version: number;
  lead_count?: number;
};

export type Contact = {
  id: string;
  name: string;
  phone: string;
  relationship: string;
  version: number;
};

export type ClientRecord = {
  hidden?: boolean;
  id: string;
  name: string;
  phone: string;
  city: string;
  date_of_birth: string;
  notes: string;
  version: number;
  contacts?: Contact[];
  leads?: LeadRecord[];
  leads_total?: number;
  leads_more?: boolean;
};

export type Activity = {
  id: string;
  text: string;
  kind: string;
  actor: string;
  created_at: string;
};

export type LeadRecord = {
  tasks?: Task[];
  task_count?: number;
  language: string;
  preferred_channel: string;
  contact_target: string;
  contact_hours: string;
  deferred_until: string;
  waiting_branch_id: string;
  waiting_branch_name: string;
  id: string;
  title: string;
  client_id: string;
  client_name: string;
  phone: string;
  assignee_id: string;
  assignee_name: string;
  branch_id: string;
  source: string;
  caller_id: string;
  caller_name: string;
  caller_relationship: string;
  caller_phone: string;
  addiction: string;
  addiction_label: string;
  readiness: string;
  readiness_label: string;
  urgent: boolean;
  referrer_id: string;
  referrer_name: string;
  stage: string;
  stage_label: string;
  stage_kind: StageKind;
  refusal_reason: string;
  next_contact_at: string;
  first_response_at: string;
  repeat_chats?: { id: string; label: string }[];
  awaiting_reply_since: string;
  created_at: string;
  version: number;
  updated_at: string;
  activities?: Activity[];
  activities_total?: number;
  activities_more?: boolean;
  client_contacts?: Pick<Contact, "id" | "name" | "relationship">[];
};

export type Choice = { value: string; label: string };

export type TaskKind =
  "call" | "consultation" | "motivation" | "visit" | "other";

export type TaskKindInfo = {
  value: TaskKind;
  label: string;
  default_title: string;
  needs_location: boolean;
};

export type LeadSource = {
  id: string;
  name: string;
  is_active: boolean;
  version: number;
};

export type PipelineMeta = {
  stages: Stage[];
  assignees: { id: string; name: string; branch_id: string | null }[];
  branches: { id: string; name: string }[];
  sources: string[];
  addictions: Choice[];
  readiness: Choice[];
  task_kinds: TaskKindInfo[];
  can_assign: boolean;
  can_send: boolean;
  can_manage_pipeline: boolean;
};

export type Page<T> = {
  items: T[];
  total: number;
  has_more: boolean;
  counts?: Record<string, number>;
};

export type Task = {
  id: string;
  title: string;
  kind: TaskKind;
  kind_label: string;
  location: string;
  team: string;
  lead_id: string;
  lead_title: string;
  client_name: string;
  assignee_name: string;
  due_at: string;
  cancelled: boolean;
  completed: boolean;
  aftercare: boolean;
  overdue: boolean;
  version: number;
};

export type TaskWeek = {
  start: string;
  days: { date: string; items: Task[] }[];
  truncated: boolean;
  limit: number;
};

export type Member = {
  id: string;
  user_id: string;
  name: string;
  email: string;
  role: Role;
  role_label: string;
  is_active: boolean;
  manageable: boolean;
  branch_id: string | null;
};

export type Invitation = {
  id: string;
  email: string;
  role: Role;
  role_label: string;
  status: "pending" | "accepted" | "revoked" | "expired";
  created_at: string;
  expires_at: string;
};

export type AuditEvent = {
  id: string;
  action: string;
  actor: string;
  created_at: string;
};

export type CallOutcome = "reached" | "no_answer" | "busy" | "wrong_number";

export type PhoneMatch = {
  client_id: string;
  client_name: string;
  matched: string;
  open_leads: { id: string; title: string; stage: string }[];
};

export type DistributionRule = {
  mode: "manual" | "round_robin" | "least_loaded";
  modes: Choice[];
  participants: string[];
  version: number;
};

export type WebForm = {
  id: string;
  name: string;
  public_key: string;
  source: string;
  branch_id: string;
  is_active: boolean;
  version: number;
  created_at: string;
};

export type CreditScope = "company" | "manager" | "consultant" | "employee";
export type KnowledgeItem = {
  origin?: string;
  title: string;
  text: string;
  branch_id: string;
};
export type AssistantInfo = {
  call_metered: boolean;
  knowledge?: KnowledgeItem[];
  semantic_installed?: boolean;
  branches?: { id: string; name: string }[];
  allowed: string[];
  features: Record<string, boolean>;
  feature_limits: Record<string, number>;
  consultant_enabled: boolean;
  can_draft: boolean;
  budget: {
    balance: number;
    limits: Record<CreditScope, number>;
    used: Record<CreditScope, number>;
    prices: Record<string, number | null>;
    history?: {
      id: number;
      amount: number;
      label: string;
      actor: string;
      action: string;
      at: string;
    }[];
  };
  configured: boolean;
  provider: string;
  external: boolean;
  transcription: boolean;
  enabled: boolean;
  allow_external: boolean;
  can_analyze: boolean;
  can_analyze_calls: boolean;
  version: number;
};

export type AssistantResult = {
  search_mode?: string;
  sources?: string[];
  automatic?: string[];
  summary: string;
  next_step: string;
  addiction: string;
  readiness: string;
  urgent: boolean;
  risks: string[];
};

export type AssistantRun = {
  applied_version?: number | null;
  remaining?: string[];
  source_version: number | null;
  applied: boolean;
  undone: boolean;
  contacted: boolean;
  credits: number;
  id: string;
  kind: "analysis" | "background" | "call" | "quality" | "summary";
  kind_label: string;
  status: "pending" | "sending" | "retry" | "done" | "failed";
  status_label: string;
  error: string;
  result: AssistantResult | Record<string, never>;
  model: string;
  created_at: string;
  finished_at: string;
};

export type ScenarioParam = {
  name: string;
  label: string;
  kind: "duration" | "stage" | "task_kind" | "text";
  choices?: { value: number | string; label: string }[];
};

export type ScenarioRecipe = {
  code: string;
  title: string;
  description: string;
  repeatable: boolean;
  params: ScenarioParam[];
};

export type Scenario = {
  id: string;
  recipe: string;
  title: string;
  description: string;
  enabled: boolean;
  params: Record<string, string | number>;
  version: number;
  problem: string;
};

export type ScenarioRunRecord = {
  id: number;
  title: string;
  summary: string;
  created_at: string;
};

export type WhatsAppTemplate = { name: string; language: string; text: string };

/** Шаблон в переписке: сервер считает число переменных {{n}}. */
export type ReplyTemplate = WhatsAppTemplate & { variables: number };

export type ChannelAccount = {
  auto_reply: boolean;
  last_checked: string | null;
  recovery: {
    through?: number;
    restored?: number;
    start?: number;
    offset?: number;
    error?: string;
    review?: string;
    applying?: boolean;
  };
  id: string;
  provider: "telegram_bot" | "whatsapp_cloud" | "instagram_login" | "waha";
  provider_label: string;
  name: string;
  external_id: string;
  source: string;
  branch_id: string;
  is_active: boolean;
  webhook_url: string;
  last_event_at: string;
  last_error: string;
  supports_templates: boolean;
  templates: WhatsAppTemplate[];
  version: number;
  verify_token?: string;
};

export type CheckinOutcome = "stable" | "struggling" | "no_contact" | "relapse";

export type AftercareCheckin = {
  id: string;
  label: string;
  due_on: string;
  outcome: CheckinOutcome | "";
  outcome_label: string;
  note: string;
  completed_at: string;
};

export type AftercareStatus = "active" | "relapse" | "completed" | "lost";

export type AftercareCase = {
  id: string;
  lead_id: string;
  client_name: string;
  assignee_name: string;
  discharged_on: string;
  status: AftercareStatus;
  status_label: string;
  next_checkin: AftercareCheckin | null;
  readmission_id: string;
  version: number;
  checkins?: AftercareCheckin[];
};

export type MyDaySection<T> = { count: number; items: T[] };

export type MyDay = {
  waiting: MyDaySection<LeadRecord>;
  overdue: MyDaySection<Task>;
  today: MyDaySection<Task>;
  contacts: MyDaySection<LeadRecord>;
  team: { waiting: number; overdue: number } | null;
};

export type AppNotification = {
  id: number;
  kind: string;
  text: string;
  url: string;
  read: boolean;
  created_at: string;
};

export type SearchResult = {
  id: string;
  name: string;
  phone: string;
  leads: { id: string; title: string; stage: string }[];
};
