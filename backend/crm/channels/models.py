import uuid
from datetime import timedelta

from django.db import models
from django.utils import timezone

from crm.accounts.models import User
from crm.organizations.models import Branch, Organization


class ChannelAccount(models.Model):
    """Подключённый канал компании: бот Telegram, номер WhatsApp Business или
    профессиональный аккаунт Instagram.

    Ключи провайдера хранятся зашифрованными (`credentials`) и не попадают в
    ответы API и журналы; секрет вебхука Telegram — только хешем.
    """

    class Provider(models.TextChoices):
        TELEGRAM = "telegram_bot", "Telegram-бот"
        WHATSAPP = "whatsapp_cloud", "WhatsApp Business (Cloud API)"
        INSTAGRAM = "instagram_login", "Instagram Direct"

    # Правила Meta: свободный текст — только в течение суток после сообщения
    # клиента. WhatsApp после этого разрешает одобренные шаблоны.
    REPLY_WINDOWS = {
        Provider.WHATSAPP: timedelta(hours=24),
        Provider.INSTAGRAM: timedelta(hours=24),
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="channel_accounts"
    )
    provider = models.CharField(max_length=30, choices=Provider.choices)
    name = models.CharField(max_length=120)
    # Видимый идентификатор: имя бота или ID номера WhatsApp — не секрет.
    external_id = models.CharField(max_length=120)
    credentials = models.TextField()
    webhook_secret_hash = models.CharField(max_length=64, blank=True)
    source = models.CharField(max_length=120, blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)
    # Смещение getUpdates для локальной разработки без HTTPS.
    poll_offset = models.BigIntegerField(default=0)
    last_error = models.CharField(max_length=120, blank=True)
    last_event_at = models.DateTimeField(null=True)
    # Одобренные в Meta шаблоны WhatsApp: [{"name", "language", "text"}].
    templates = models.JSONField(default=list, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "external_id"],
                condition=models.Q(is_active=True),
                name="crm_unique_active_channel",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    provider__in=["telegram_bot", "whatsapp_cloud", "instagram_login"]
                ),
                name="crm_valid_channel_provider",
            ),
        ]

    @property
    def supports_templates(self):
        return self.provider == self.Provider.WHATSAPP

    def reply_window_open(self, last_inbound_at, now=None):
        """Можно ли сейчас ответить свободным текстом."""
        window = self.REPLY_WINDOWS.get(self.provider)
        if window is None:
            return True
        return (
            bool(last_inbound_at)
            and (now or timezone.now()) - last_inbound_at <= window
        )


class ChannelDelivery(models.Model):
    """Отправка ответа клиенту — запись очереди `core/outbox`."""

    class Status(models.TextChoices):
        PENDING = "pending", "Отправляется"
        SENDING = "sending", "Отправляется"
        RETRY = "retry", "Повтор отправки"
        SENT = "sent", "Отправлено"
        FAILED = "failed", "Не отправлено"

    message = models.OneToOneField(
        "crm.Message",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="delivery",
    )
    account = models.ForeignKey(
        ChannelAccount, on_delete=models.CASCADE, related_name="deliveries"
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=120, blank=True)
    sent_at = models.DateTimeField(null=True)
    # Шаблон WhatsApp вместо свободного текста: {"name", "language", "params"}.
    template = models.JSONField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "next_attempt_at"])]
