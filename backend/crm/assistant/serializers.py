from . import billing, credits, router
from .models import CreditEntry


def budget_data(org, user_id, settings, history=False):
    state = credits.snapshot(org, user_id)
    state["limits"] = {key: getattr(settings, key + "_limit") for key in state["used"]}
    from crm.core.errors import ApiError

    from .billing import price

    state["prices"] = {}

    for kind in credits.TARIFFS:
        try:
            state["prices"][kind] = price(
                router.resolve(settings, kind), kind, 60 if kind == "call" else 0
            )["credits"]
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
        "applied_version": run.applied.get("version"),
        "applied": bool(run.applied),
        "remaining": [
            k
            for k in ("readiness", "addiction", "urgent")
            if run.result.get(k) and k not in run.applied.get("before", {})
        ]
        if run.kind == "background" and run.applied and not run.applied.get("undone")
        else [],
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
    settings = available.settings
    by_kind = {kind: available.for_kind(kind) for kind in router.KINDS}
    calls = by_kind["call"]
    active = [a.kit for a in by_kind.values() if a.kit]
    return {
        "configured": bool(active),
        "provider": ", ".join(dict.fromkeys(k.label for k in active)),
        "external": any(k.external for k in active),
        "call_metered": bool(calls.kit and calls.kit.metered),
        "transcription": bool(calls.kit and calls.kit.transcriber()),
        "features": settings.features,
        "feature_limits": settings.feature_limits,
        "allowed": sorted(
            k for k in billing.FEATURES if by_kind.get(k, available).permitted(k)
        ),
        "enabled": settings.enabled,
        "consultant_enabled": settings.consultant_enabled,
        "can_draft": by_kind["draft"].drafts,
        "allow_external": settings.allow_external,
        "can_analyze": available.analysis,
        "can_analyze_calls": calls.calls,
        "version": settings.version,
    }
