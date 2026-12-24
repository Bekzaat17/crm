import {
  Activity,
  BarChart3,
  CheckSquare,
  HeartHandshake,
  Inbox,
  Layers3,
  Puzzle,
  Settings,
  Sun,
  UserRound,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { Perm } from "@/lib/types";

export type NavItem = {
  /** Путь относительно /c/{companyId}. */
  path: string;
  label: string;
  description: string;
  icon: LucideIcon;
  perm?: Perm;
};

export const NAVIGATION: NavItem[] = [
  {
    path: "",
    label: "Мой день",
    description: "Что сделать сегодня по вашим обращениям.",
    icon: Sun,
  },
  {
    path: "/inbox",
    label: "Входящие",
    description:
      "Заявки, на которые ещё не ответили. Позвоните и отметьте итог звонка.",
    icon: Inbox,
  },
  {
    path: "/leads",
    label: "Воронка",
    description:
      "Обращения по этапам. Перетащите карточку, чтобы сменить этап.",
    icon: Layers3,
  },
  {
    path: "/settings/extension",
    label: "Расширение Chrome",
    description:
      "Скачайте расширение для работы с чатами и подключите его к CRM.",
    icon: Puzzle,
  },
  {
    path: "/clients",
    label: "Клиенты",
    description: "Карточки клиентов и контактные лица.",
    icon: UserRound,
  },
  {
    path: "/tasks",
    label: "Задачи",
    description: "Задачи менеджеров, сроки и следующие контакты.",
    icon: CheckSquare,
  },
  {
    path: "/aftercare",
    label: "Сопровождение",
    description:
      "Выпускники после выписки: плановые звонки, срывы и повторные поступления.",
    icon: HeartHandshake,
  },
  {
    path: "/analytics",
    label: "Аналитика",
    description: "Сколько обратились, поступили и отказались за период.",
    icon: BarChart3,
  },
  {
    path: "/team",
    label: "Команда",
    description: "Сотрудники, роли, приглашения и доступ к компании.",
    icon: Users,
    perm: "manage_team",
  },
  {
    path: "/activity",
    label: "История действий",
    description: "Изменения в компании и управление доступом.",
    icon: Activity,
    perm: "view_audit",
  },
  {
    path: "/settings",
    label: "Настройки",
    description: "Компания, филиалы, воронка, приём заявок и уведомления.",
    icon: Settings,
  },
];

/** Активный раздел: самый длинный совпавший префикс пути. */
export function activeNav(pathname: string, base: string) {
  const relative = pathname.slice(base.length) || "";
  return [...NAVIGATION]
    .sort((a, b) => b.path.length - a.path.length)
    .find((item) =>
      item.path === ""
        ? relative === "" || relative === "/"
        : relative === item.path || relative.startsWith(`${item.path}/`),
    );
}
