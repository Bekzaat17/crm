from django.utils import timezone

# Связи, которые читает task_data.
TASK_RELATED = ("lead__client", "lead__assignee__user", "aftercare_checkin")


def task_data(task):
    return {
        "id": str(task.id),
        "title": task.title,
        "kind": task.kind,
        "kind_label": task.get_kind_display(),
        "location": task.location,
        "team": task.team,
        "lead_id": str(task.lead_id),
        "lead_title": task.lead.title,
        "client_name": task.lead.client.name,
        "assignee_name": task.lead.assignee.user.name,
        "due_at": task.due_at.isoformat(),
        "aftercare": hasattr(task, "aftercare_checkin"),
        "completed": bool(task.completed_at),
        "cancelled": bool(task.cancelled_at),
        "overdue": not task.cancelled_at
        and not task.completed_at
        and task.due_at <= timezone.now(),
        "version": task.version,
    }


def kind_data(policy):
    return {
        "value": policy.kind.value,
        "label": policy.kind.label,
        "default_title": policy.default_title,
        "needs_location": policy.needs_location,
    }
