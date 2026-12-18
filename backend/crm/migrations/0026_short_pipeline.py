"""Переносим только известные стандартные схемы. Исторические этапы остаются."""

from django.db import migrations, models
from django.db.models import F


def simplify(apps, schema_editor):
    Org, Stage, Lead, Activity, Change, Scenario = [
        apps.get_model("crm", name)
        for name in (
            "Organization",
            "PipelineStage",
            "Lead",
            "LeadActivity",
            "LeadStageChange",
            "Scenario",
        )
    ]
    legacy = [
        "Новое",
        "В работе",
        "Консультация",
        "Ожидаем поступление",
        "Поступил",
        "Отказ",
    ]
    rehab = [
        "Новое",
        "Консультация",
        "Мотивация",
        "Выезд",
        "Детокс",
        "Поступил",
        "Отказ",
    ]
    for org in Org.objects.iterator():
        stages = list(
            Stage.objects.filter(organization=org, is_active=True).order_by(
                "position", "created_at"
            )
        )
        if [s.name for s in stages] not in (legacy, rehab) or [
            s.kind for s in stages
        ] != ["open"] * (len(stages) - 2) + ["admitted", "refused"]:
            continue
        old = stages[1:-2]
        referenced = {
            p.get("stage")
            for p in Scenario.objects.filter(
                organization=org, recipe="stage_task"
            ).values_list("params", flat=True)
        }
        if any(str(s.pk) in referenced for s in old):
            continue
        contacted = Stage.objects.create(
            organization=org, name="Связались", position=1, kind="open", color="#2563eb"
        )
        agreed = Stage.objects.create(
            organization=org,
            name="Согласовали поступление",
            position=2,
            kind="open",
            color="#7c3aed",
        )
        for stage in old:
            target = (
                agreed
                if stage.name in ("Ожидаем поступление", "Выезд", "Детокс")
                else contacted
            )
            rows = Lead.objects.filter(organization=org, stage=stage)
            while ids := list(rows.values_list("pk", flat=True)[:500]):
                Activity.objects.bulk_create(
                    [
                        Activity(
                            lead_id=pk,
                            actor=None,
                            kind="changed",
                            text=f"Упрощение воронки: {stage.name} → {target.name}",
                        )
                        for pk in ids
                    ]
                )
                Change.objects.bulk_create(
                    [
                        Change(
                            lead_id=pk,
                            actor_id=None,
                            from_stage=stage,
                            to_stage=target,
                        )
                        for pk in ids
                    ]
                )
                rows.filter(pk__in=ids).update(stage=target, version=F("version") + 1)
            Stage.objects.filter(pk=stage.pk).update(
                is_active=False, version=F("version") + 1
            )
        for position, stage in enumerate(stages[-2:], 3):
            Stage.objects.filter(pk=stage.pk).update(
                position=position, version=F("version") + 1
            )


class Migration(migrations.Migration):
    dependencies = [("crm", "0025_intake_workflow")]
    operations = [
        migrations.AlterField(
            model_name="leadstagechange",
            name="actor",
            field=models.ForeignKey(null=True, on_delete=models.PROTECT, to="crm.user"),
        ),
        migrations.RunPython(simplify, migrations.RunPython.noop),
    ]
