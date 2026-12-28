"use client";
import Link from "next/link";
import "./settings.css";
import { usePathname, useRouter } from "next/navigation";
import {
  Building2,
  ListFilter,
  Tags,
  Inbox,
  Workflow,
  ChartNoAxesCombined,
  Sparkles,
  Hospital,
  Bell,
  Puzzle,
  type LucideIcon,
} from "lucide-react";
import type { Perm } from "@/lib/types";
import { PageHeading } from "@/components/ui/page-heading";
import { useCompany } from "@/components/workspace/company-context";

type Section = { path: string; label: string; perm?: Perm; icon: LucideIcon };
const groups: { title: string; items: Section[] }[] = [
  {
    title: "Компания",
    items: [
      { path: "", label: "Филиалы", icon: Building2 },
      {
        path: "/centers",
        label: "Центры RehubPro",
        perm: "manage_centers",
        icon: Hospital,
      },
      { path: "/notifications", label: "Уведомления", icon: Bell },
      { path: "/extension", label: "Расширение браузера", icon: Puzzle },
    ],
  },
  {
    title: "Работа с заявками",
    items: [
      {
        path: "/intake",
        label: "Приём заявок",
        perm: "manage_intake",
        icon: Inbox,
      },
      {
        path: "/pipeline",
        label: "Этапы воронки",
        perm: "manage_pipeline",
        icon: ListFilter,
      },
      {
        path: "/sources",
        label: "Источники",
        perm: "manage_pipeline",
        icon: Tags,
      },
      {
        path: "/scenarios",
        label: "Сценарии",
        perm: "manage_automation",
        icon: Workflow,
      },
    ],
  },
  {
    title: "Искусственный интеллект",
    items: [
      {
        path: "/assistant",
        label: "ИИ и кредиты",
        perm: "manage_ai",
        icon: Sparkles,
      },
      {
        path: "/usage",
        label: "Расходы ИИ",
        perm: "view_all_leads",
        icon: ChartNoAxesCombined,
      },
    ],
  },
];

export function SettingsTabs({ children }: { children: React.ReactNode }) {
  const { base, can, organization } = useCompany();
  const pathname = usePathname();
  const router = useRouter();
  const settings = base + "/settings";
  const visible = groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => !item.perm || can(item.perm)),
    }))
    .filter((group) => group.items.length);
  return (
    <>
      <PageHeading eyebrow={organization.name} title="Настройки" />
      <div className="settings-layout">
        <nav className="settings-menu" aria-label="Разделы настроек">
          {visible.map((group) => (
            <div key={group.title}>
              <h2>{group.title}</h2>
              {group.items.map(({ path, label, icon: Icon }) => (
                <Link
                  key={path}
                  href={settings + path}
                  aria-current={
                    pathname === settings + path ? "page" : undefined
                  }
                >
                  <Icon size={16} aria-hidden />
                  {label}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <select
          className="settings-picker"
          aria-label="Раздел настроек"
          value={pathname}
          onChange={(e) => router.push(e.target.value)}
        >
          {!visible.some((g) =>
            g.items.some((t) => settings + t.path === pathname),
          ) && (
            <option value={pathname} disabled>
              Выберите раздел
            </option>
          )}
          {visible.map((g) => (
            <optgroup label={g.title} key={g.title}>
              {g.items.map((t) => (
                <option key={t.path} value={settings + t.path}>
                  {t.label}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <div className="settings-body">{children}</div>
      </div>
    </>
  );
}

/** Раздел без права доступа: сервер всё равно отклонит запросы. */
export function RequirePerm({
  perm,
  children,
}: {
  perm: Perm;
  children: React.ReactNode;
}) {
  const { can } = useCompany();
  if (!can(perm))
    return (
      <div className="empty-state compact">
        <h3>Недостаточно прав</h3>
        <p>Этот раздел доступен владельцу и администратору компании.</p>
      </div>
    );
  return children;
}
