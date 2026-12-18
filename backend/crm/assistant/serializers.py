from . import billing, credits
from .models import CreditEntry


def budget_data(org, user_id, settings, history=False):
    state = credits.snapshot(org, user_id)
    state["limits"] = {key: getattr(settings, key + "_limit") for key in state["used"]}
    from crm.core.errors import ApiError

    from .billing import price
    from .services import configured_kit

    state["prices"] = {}
    kit = configured_kit()
    for kind in credits.TARIFFS:
        try:
            state["prices"][kind] = price(kit, kind, 60 if kind == "call" else 0)[
                "credits"
            ]
        except ApiError:
            state["prices"][kind] = None
    if history:
        entries = (
            CreditEntry.objects.filter(organization_id=org)
            .select_related("run__requested_by")
            .order_by("-id")[:30]
        )
        state["history"] = [
            dict(
                id=e.pk,
                label=e.get_kind_display(),
                amount=e.amount,
                at=e.created_at.isoformat(),
                actor=e.run.requested_by.name if e.run_id else "",
                action=e.run.get_kind_display() if e.run_id else "",
            )
            for e in entries
        ]
    return state


def run_data(run):
    return {
        "id": str(run.id),
        "credits": run.credits,
        "source_version": run.source_version,
        "applied": bool(run.applied),
        "undone": bool(run.applied.get("undone")),
        "kind": run.kind,
        "kind_label": run.get_kind_display(),
        "status": run.status,
        "status_label": run.get_status_display(),
        "error": run.last_error,
        "result": run.result,
        "model": run.model,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else "",
    }


def availability_data(available):
    kit, settings = available.kit, available.settings
    return {
        "configured": kit is not None,
        "provider": kit.label if kit else "",
        "external": bool(kit and kit.external),
        "transcription": bool(kit and kit.transcriber()),
        "features": settings.features,
        "feature_limits": settings.feature_limits,
        "allowed": sorted(k for k in billing.FEATURES if available.permitted(k)),
        "enabled": settings.enabled,
        "consultant_enabled": settings.consultant_enabled,
        "can_draft": available.drafts,
        "allow_external": settings.allow_external,
        "can_analyze": available.analysis,
        "can_analyze_calls": available.calls,
        "version": settings.version,
    }
