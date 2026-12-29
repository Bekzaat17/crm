from django.utils import timezone


def client_data(c, detail=False):
    data = dict(
        id=str(c.id),
        name=c.name,
        phone=c.phone,
        city=c.city,
        date_of_birth=c.date_of_birth.isoformat() if c.date_of_birth else "",
        notes=c.notes,
        version=c.version,
    )
    if detail:
        data["contacts"] = [
            dict(
                id=str(r.id),
                name=r.name,
                phone=r.phone,
                relationship=r.relationship,
                version=r.version,
            )
            for r in c.contacts.order_by("name")
        ]
    return data


# Связи, которые читает lead_data: выборки для списков подгружают их сразу.
LEAD_RELATED = (
    "client",
    "assignee__user",
    "stage",
    "caller",
    "referrer",
    "waiting_branch",
)


def lead_data(lead):
    return dict(
        id=str(lead.id),
        language=lead.language,
        preferred_channel=lead.preferred_channel,
        contact_target=lead.contact_target,
        contact_hours=lead.contact_hours,
        waiting_branch_id=str(lead.waiting_branch_id) if lead.waiting_branch_id else "",
        waiting_branch_name=lead.waiting_branch.name if lead.waiting_branch_id else "",
        deferred_until=lead.deferred_until.isoformat()
        if lead.deferred_until and lead.deferred_until > timezone.now()
        else "",
        title=lead.title,
        client_id=str(lead.client_id),
        client_name=lead.client.name,
        phone=lead.client.phone,
        assignee_id=str(lead.assignee_id),
        assignee_name=lead.assignee.user.name,
        branch_id=str(lead.branch_id),
        source=lead.source,
        caller_id=str(lead.caller_id) if lead.caller_id else "",
        caller_name=lead.caller.name if lead.caller_id else "",
        caller_relationship=lead.caller.relationship if lead.caller_id else "",
        caller_phone=lead.caller.phone if lead.caller_id else "",
        addiction=lead.addiction,
        addiction_label=lead.get_addiction_display() if lead.addiction else "",
        readiness=lead.readiness,
        readiness_label=lead.get_readiness_display() if lead.readiness else "",
        is_repeat=lead.is_repeat,
        relapse=lead.relapse,
        urgent=lead.urgent,
        referrer_id=str(lead.referrer_id) if lead.referrer_id else "",
        referrer_name=lead.referrer.name if lead.referrer_id else "",
        stage=str(lead.stage_id),
        stage_label=lead.stage.name,
        stage_kind=lead.stage.kind,
        refusal_reason=lead.refusal_reason,
        next_contact_at=lead.next_contact_at.isoformat()
        if lead.next_contact_at
        else "",
        first_response_at=lead.first_response_at.isoformat()
        if lead.first_response_at
        else "",
        created_at=lead.created_at.isoformat(),
        awaiting_reply_since=lead.awaiting_reply_since.isoformat()
        if lead.awaiting_reply_since
        else "",
        version=lead.version,
        updated_at=lead.updated_at.isoformat(),
    )


def stage_data(stage):
    data = dict(
        id=str(stage.id),
        name=stage.name,
        kind=stage.kind,
        kind_label=stage.get_kind_display(),
        color=stage.color,
        position=stage.position,
        is_active=stage.is_active,
        version=stage.version,
    )
    if hasattr(stage, "lead_count"):
        data["lead_count"] = stage.lead_count
    return data


def source_data(source):
    return dict(
        id=str(source.id),
        name=source.name,
        is_active=source.is_active,
        version=source.version,
    )


def choices_data(choices):
    """Перечень для выпадающего списка без пустого значения «Не указано»."""
    return [dict(value=value, label=label) for value, label in choices if value]


def search_result(client, leads):
    """Карточка в глобальном поиске с последними обращениями."""
    return {
        "id": str(client.id),
        "name": client.name,
        "phone": client.phone,
        "leads": [
            {
                "id": str(lead["id"]),
                "title": lead["title"],
                "stage": lead["stage__name"],
            }
            for lead in leads
        ],
    }
