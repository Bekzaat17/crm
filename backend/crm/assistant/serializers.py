def run_data(run):
    return {
        "id": str(run.id),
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
        "enabled": settings.enabled,
        "allow_external": settings.allow_external,
        "can_analyze": available.analysis,
        "can_analyze_calls": available.calls,
        "version": settings.version,
    }
