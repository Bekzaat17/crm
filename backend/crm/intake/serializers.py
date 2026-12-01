from crm.core.phones import phone_digits
from crm.sales.models import PipelineStage


def match_data(client, member_leads, raw_phone):
    digits = phone_digits(raw_phone)
    caller = next((c for c in client.contacts.all() if c.phone_digits == digits), None)
    open_leads = [
        lead
        for lead in member_leads
        if lead.client_id == client.pk and lead.stage.kind == PipelineStage.Kind.OPEN
    ]
    return {
        "client_id": str(client.id),
        "client_name": client.name,
        "matched": (
            f"{caller.name} ({caller.relationship})" if caller else "телефон клиента"
        ),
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
