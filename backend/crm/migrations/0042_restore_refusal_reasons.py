"""Восстановить только однозначные причины из старых записей истории."""

from datetime import timedelta

from django.db import migrations
from django.db.models import Q


def restore_reasons(apps, schema_editor):
    db = schema_editor.connection.alias
    changes = apps.get_model("crm", "LeadStageChange").objects.using(db)
    activities = apps.get_model("crm", "LeadActivity").objects.using(db)
    refusals = (
        changes.filter(to_stage__kind="refused", refusal_reason="")
        .exclude(from_stage__kind="refused")
        .select_related("from_stage", "to_stage", "lead")
    )
    for change in refusals.iterator(chunk_size=500):
        reason = ""
        if change.from_stage_id:
            prefix = f"Этап: {change.from_stage.name} → {change.to_stage.name}; Причина отказа: "
            # Запись истории создавалась в той же транзакции сразу после перехода.
            records = list(
                activities.filter(
                    lead_id=change.lead_id,
                    actor_id=change.actor_id,
                    kind="changed",
                    created_at__gte=change.at,
                    created_at__lt=change.at + timedelta(seconds=1),
                    text__startswith=prefix,
                ).values_list("text", flat=True)[:2]
            )
            if len(records) == 1:
                candidate = records[0].removeprefix(prefix)
                if "; " not in candidate and len(candidate) <= 500:
                    reason = candidate
        # Текущая причина применима лишь к последнему непрерывному отказу.
        if (
            not reason
            and change.lead.refusal_reason
            and not changes.filter(
                Q(at__gt=change.at) | Q(at=change.at, pk__gt=change.pk),
                lead_id=change.lead_id,
            )
            .exclude(to_stage__kind="refused")
            .exists()
        ):
            reason = change.lead.refusal_reason
        if reason:
            changes.filter(pk=change.pk).update(refusal_reason=reason)


class Migration(migrations.Migration):
    dependencies = [("crm", "0041_call_scope_and_refusal_snapshot")]
    operations = [migrations.RunPython(restore_reasons, migrations.RunPython.noop)]
