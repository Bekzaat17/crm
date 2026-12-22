import uuid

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
        WAHA = "waha", "WhatsApp по QR"
        WHATSAPP = "whatsapp_cloud", "WhatsApp Business (Cloud API)"
        INSTAGRAM = "instagram_login", "Instagram Direct"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="channel_accounts"
    )
    provider = models.CharField(max_length=30, choices=Provider.choices)
    name = models.CharField(max_length=120)
    # Видимый идентификатор: имя бота или ID номера WhatsApp — не секрет.
    external_id = models.CharField(max_length=120)
    auto_reply = models.BooleanField(default=False)
    recovery = models.JSONField(default=dict, blank=True)
    last_checked = models.DateTimeField(null=True)
    waha_slot = models.CharField(max_length=80, null=True, unique=True)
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
                    provider__in=[
                        "telegram_bot",
                        "whatsapp_cloud",
                        "instagram_login",
                        "waha",
                    ]
                ),
                name="crm_valid_channel_provider",
            ),
        ]


class ChannelDelivery(models.Model):
    """Отправка ответа клиенту — запись очереди `core/outbox`."""

    class Status(models.TextChoices):
        PENDING = "pending", "Отправляется"
        SENDING = "sending", "Отправляется"
        RETRY = "retry", "Повтор отправки"
        SENT = "sent", "Отправлено"
        FAILED = "failed", "Не отправлено"
        UNKNOWN = "unknown", "На сверке"

    automatic_for = models.OneToOneField(
        "crm.Message",
        null=True,
        on_delete=models.PROTECT,
        related_name="automatic_delivery",
    )
    dispatch_started = models.DateTimeField(null=True)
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


class ChatAlias(models.Model):
    account = models.ForeignKey(ChannelAccount, on_delete=models.CASCADE)
    conversation = models.ForeignKey("crm.Conversation", on_delete=models.CASCADE)
    address = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "address"], name="crm_unique_chat_alias"
            )
        ]


class HistoryItem(models.Model):
    """Временный зашифрованный буфер окна, полученного в обратном порядке."""

    account = models.ForeignKey(
        ChannelAccount, on_delete=models.CASCADE, related_name="history_items"
    )
    stamp = models.BigIntegerField()
    outgoing = models.BooleanField()
    key = models.CharField(max_length=64)
    payload = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "key"], name="crm_history_item_once"
            )
        ]
        indexes = [models.Index(fields=["account", "stamp", "outgoing", "id"])]
