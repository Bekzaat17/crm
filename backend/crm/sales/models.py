import uuid

from django.db import models
from django.utils import timezone

from crm.accounts.models import User
from crm.organizations.models import Branch, Membership, Organization


class Client(models.Model):
    hidden_by = models.ManyToManyField(
        Membership, blank=True, related_name="hidden_clients"
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    name = models.CharField("ФИО клиента", max_length=240)
    phone = models.CharField("Телефон", max_length=40, blank=True)
    # Только цифры: поиск клиента по номеру собеседника в мессенджере.
    phone_digits = models.CharField(max_length=20, blank=True, db_index=True)
    city = models.CharField("Город", max_length=120, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class RelatedContact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        Client, on_delete=models.CASCADE, related_name="contacts"
    )
    name = models.CharField(max_length=240)
    relationship = models.CharField(max_length=80)
    phone = models.CharField(max_length=40, blank=True)
    phone_digits = models.CharField(max_length=20, blank=True, db_index=True)
    version = models.PositiveIntegerField(default=1)


class PipelineStage(models.Model):
    """Настраиваемый этап воронки компании.

    Название и порядок задаёт компания; бизнес-правила опираются только на тип:
    открытый этап, поступление или отказ.
    """

    class Kind(models.TextChoices):
        OPEN = "open", "В работе"
        ADMITTED = "admitted", "Поступил"
        REFUSED = "refused", "Отказ"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="pipeline_stages"
    )
    name = models.CharField("Название этапа", max_length=80)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OPEN)
    color = models.CharField(max_length=7, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["open", "admitted", "refused"]),
                name="crm_valid_stage_kind",
            ),
            models.UniqueConstraint(
                fields=["organization", "name"],
                condition=models.Q(is_active=True),
                name="crm_unique_active_stage_name",
            ),
        ]
        indexes = [models.Index(fields=["organization", "is_active", "position"])]

    @property
    def is_closed(self):
        return self.kind != self.Kind.OPEN


class LeadSource(models.Model):
    """Источник обращений компании: справочник для формы и аналитики.

    В обращении хранится название источника: переименование справочника не
    меняет уже собранную статистику.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="lead_sources"
    )
    name = models.CharField("Источник", max_length=120)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                condition=models.Q(is_active=True),
                name="crm_unique_active_source_name",
            )
        ]


class Addiction(models.TextChoices):
    NOT_SET = "", "Не указано"
    ALCOHOL = "alcohol", "Алкоголь"
    DRUGS = "drugs", "Наркотики"
    GAMBLING = "gambling", "Игровая зависимость"
    MIXED = "mixed", "Сочетанная"
    OTHER = "other", "Другое"


class Readiness(models.TextChoices):
    """Отношение самого пациента к лечению — главное препятствие поступления."""

    NOT_SET = "", "Не указано"
    AGREES = "agrees", "Согласен на лечение"
    DOUBTS = "doubts", "Сомневается"
    REFUSES = "refuses", "Против лечения"
    UNAWARE = "unaware", "Не знает об обращении"


class Language(models.TextChoices):
    RU = "ru", "Русский"
    KK = "kk", "Қазақша"


class Channel(models.TextChoices):
    CALL = "call", "Звонок"
    WHATSAPP = "whatsapp", "WhatsApp"
    TELEGRAM = "telegram", "Telegram"


class Recipient(models.TextChoices):
    PATIENT = "patient", "Только пациент"
    CALLER = "caller", "Только контактное лицо"
    NONE = "none", "Не связываться"


class Lead(models.Model):
    language = models.CharField(max_length=2, choices=Language.choices, blank=True)
    preferred_channel = models.CharField(
        max_length=12, choices=Channel.choices, blank=True
    )
    contact_target = models.CharField(
        max_length=10, choices=Recipient.choices, blank=True
    )
    contact_hours = models.CharField(max_length=80, blank=True)
    deferred_until = models.DateTimeField(null=True, blank=True, db_index=True)
    waiting_branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="waiting_leads",
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="leads")
    assignee = models.ForeignKey(
        Membership, on_delete=models.PROTECT, related_name="leads"
    )
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    stage = models.ForeignKey(
        PipelineStage, on_delete=models.PROTECT, related_name="leads"
    )
    title = models.CharField(max_length=240)
    source = models.CharField(max_length=120, blank=True)
    # Кто обратился: родственник из карточки клиента; пусто — сам клиент.
    caller = models.ForeignKey(
        RelatedContact,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    addiction = models.CharField(
        max_length=20, choices=Addiction.choices, blank=True, default=""
    )
    readiness = models.CharField(
        max_length=20, choices=Readiness.choices, blank=True, default=""
    )
    is_repeat = models.BooleanField(default=False)
    relapse = models.BooleanField(default=False)
    urgent = models.BooleanField(default=False)
    # Выпускник, который порекомендовал центр (источник «Рекомендация выпускника»).
    referrer = models.ForeignKey(
        Client,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="referrals",
    )
    refusal_reason = models.CharField(max_length=500, blank=True)
    next_contact_at = models.DateTimeField(null=True, blank=True)
    # Первая попытка связаться (итог звонка или смена этапа). Пусто — заявка
    # во «Входящих» и ждёт ответа; разница с created_at — скорость реакции.
    first_response_at = models.DateTimeField(null=True, blank=True)
    # Клиент написал в мессенджер, а ему ещё не ответили — с этого момента.
    awaiting_reply_since = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def mark_responded(self, at):
        if self.first_response_at is None:
            self.first_response_at = at

    def message_received(self, at):
        self.deferred_until = None
        if self.awaiting_reply_since is None:
            self.awaiting_reply_since = at

    def replied(self, at):
        self.awaiting_reply_since = None
        self.mark_responded(at)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "stage", "-updated_at"]),
            models.Index(
                fields=["organization", "created_at"],
                condition=models.Q(first_response_at__isnull=True),
                name="crm_lead_awaiting_idx",
            ),
            # Напоминания и «Пора связаться» ищут наступивший следующий контакт.
            models.Index(
                fields=["next_contact_at"],
                condition=models.Q(next_contact_at__isnull=False),
                name="crm_lead_next_contact_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(addiction__in=Addiction.values),
                name="crm_valid_lead_addiction",
            ),
            models.CheckConstraint(
                condition=models.Q(readiness__in=Readiness.values),
                name="crm_valid_lead_readiness",
            ),
        ]


class LeadActivity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="activities")
    # Пусто — запись сделал сценарий автоматизации, а не сотрудник.
    actor = models.ForeignKey(User, null=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class LeadStageChange(models.Model):
    """Переход обращения между этапами — основа аналитики воронки.

    Пишется при создании (from_stage пуст), переносе и архивировании этапа.
    История не редактируется: аналитика за прошлые периоды не должна меняться.
    """

    id = models.BigAutoField(primary_key=True)
    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name="stage_changes"
    )
    from_stage = models.ForeignKey(
        PipelineStage, on_delete=models.PROTECT, null=True, related_name="+"
    )
    to_stage = models.ForeignKey(
        PipelineStage, on_delete=models.PROTECT, related_name="+"
    )
    actor = models.ForeignKey(User, null=True, on_delete=models.PROTECT)
    refusal_reason = models.CharField(max_length=500, blank=True)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["lead", "at"])]
