"""Что сотрудник видит в центре уведомлений компании."""

from .models import Notification

FEED_SIZE = 30


def feed_for(member):
    """Уведомления сотрудника в компании, новые сверху."""
    return Notification.objects.filter(
        user_id=member.user_id, organization_id=member.organization_id
    ).order_by("-created_at", "-id")
