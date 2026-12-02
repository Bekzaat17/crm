from .services import webhook_url


def channel_data(account):
    """Ключи провайдера не возвращаются: только видимые сведения о канале."""
    return {
        "id": str(account.id),
        "provider": account.provider,
        "provider_label": account.get_provider_display(),
        "name": account.name,
        "external_id": account.external_id,
        "source": account.source,
        "branch_id": str(account.branch_id),
        "is_active": account.is_active,
        "webhook_url": webhook_url(account),
        "last_event_at": account.last_event_at.isoformat()
        if account.last_event_at
        else "",
        "last_error": account.last_error,
        "templates": account.templates,
        "version": account.version,
    }
