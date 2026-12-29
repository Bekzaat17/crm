from crm.core.phones import phone_digits
from crm.sales.models import PipelineStage


def match_data(client, member_leads, raw_phone, previous=None):
    digits = phone_digits(raw_phone)
    callers = [
        {"caller_name": c.name, "relationship": c.relationship}
        for c in client.contacts.all()
        if c.phone_digits == digits
    ]
    if client.phone_digits == digits:
        callers.insert(0, {"caller_name": client.name, "relationship": ""})
    shared = len(callers) > 1
    caller = (
        callers[0] if len(callers) == 1 else {"caller_name": "", "relationship": ""}
    )
    matched = "телефон клиента"
    if shared:
        matched = "общий номер, выберите звонящего"
    elif caller["relationship"]:
        matched = f"{caller['caller_name']} ({caller['relationship']})"
    open_leads = [
        lead
        for lead in member_leads
        if lead.client_id == client.pk and lead.stage.kind == PipelineStage.Kind.OPEN
    ]
    return {
        "client_id": str(client.id),
        "client_name": client.name,
        **caller,
        "callers": callers if shared else [],
        "previous": {
            "id": str(previous.id),
            "stage": previous.stage.name,
            "created_at": previous.created_at.isoformat(),
        }
        if previous
        else None,
        "matched": matched,
        "open_leads": [
            {"id": str(lead.id), "title": lead.title, "stage": lead.stage.name}
            for lead in open_leads
        ],
    }


def rule_data(rule, candidates):
    return {
        "mode": rule.mode,
        "modes": [{"value": v, "label": label} for v, label in rule.Mode.choices],
        "participants": [str(m.pk) for m in candidates],
        "version": rule.version,
    }


def form_data(form):
    return {
        "id": str(form.id),
        "name": form.name,
        "public_key": form.public_key,
        "source": form.source,
        "branch_id": str(form.branch_id),
        "is_active": form.is_active,
        "version": form.version,
        "created_at": form.created_at.isoformat(),
    }
