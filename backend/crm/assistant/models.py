import uuid

from django.db import models
from django.utils import timezone

from crm.accounts.models import User
from crm.organizations.models import Organization
from crm.sales.models import Lead


class AssistantSettings(models.Model):
    """Включение помощника компанией и согласие на внешнего провайдера."""

    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    routing = models.JSONField(default=dict, blank=True)
    knowledge = models.JSONField(default=list, blank=True)
    features = models.JSONField(default=dict, blank=True)
    feature_limits = models.JSONField(default=dict, blank=True)
    consultant_enabled = models.BooleanField(default=False)
    company_limit = models.PositiveIntegerField(default=100)
    manager_limit = models.PositiveIntegerField(default=100)
    consultant_limit = models.PositiveIntegerField(default=100)
    employee_limit = models.PositiveIntegerField(default=100)
    enabled = models.BooleanField(default=False)
    # Обезличенная история уходит в OpenAI или Anthropic только с этим согласием.
    allow_external = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)


class KnowledgeVector(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64)
    embedding = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "digest"], name="crm_knowledge_vector_once"
            )
        ]


class AssistantRun(models.Model):
    """Запрос к помощнику — запись очереди `core/outbox`.

    Аудиозапись звонка хранится зашифрованной только до обработки.
    """

    class Kind(models.TextChoices):
        DRAFT = "draft", "Черновик ответа"
        BACKGROUND = "background", "Авторазбор переписки"
        ANALYSIS = "analysis", "Разбор истории"
        QUALITY = "quality", "Контроль качества"
        SUMMARY = "summary", "Сводка руководителя"
        REPORT = "report", "Отчёт RehabPro"
        TRANSLATE = "translate", "Перевод RehabPro"
        CALL = "call", "Разбор звонка"

    class Status(models.TextChoices):
        PENDING = "pending", "В очереди"
        SENDING = "sending", "Выполняется"
        RETRY = "retry", "Ожидает повтора"
        DONE = "done", "Готово"
        FAILED = "failed", "Не выполнено"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="+"
    )
    lead = models.ForeignKey(
        Lead, null=True, on_delete=models.CASCADE, related_name="assistant_runs"
    )
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    chat = models.ForeignKey(
        "crm.Conversation", null=True, on_delete=models.PROTECT, related_name="+"
    )
    pricing = models.JSONField(default=dict, blank=True)
    checkpoint = models.TextField(blank=True)
    settings_version = models.PositiveIntegerField(null=True)
    context_stamp = models.CharField(max_length=100, blank=True)
    seconds = models.PositiveIntegerField(default=0)
    operation = models.UUIDField(null=True, unique=True)
    request_hash = models.CharField(max_length=64, blank=True)
    source_version = models.PositiveIntegerField(null=True)
    credits = models.PositiveIntegerField(default=0)
    applied = models.JSONField(default=dict, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=120, blank=True)
    audio = models.TextField(blank=True)
    audio_name = models.CharField(max_length=200, blank=True)
    result = models.JSONField(default=dict, blank=True)
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_attempt_at"]),
            models.Index(fields=["lead", "-created_at"]),
        ]


class CreditEntry(models.Model):
    """Неизменяемое движение по общему счёту. Сумма движений — доступный остаток."""

    class Kind(models.TextChoices):
        TRIAL = "trial", "Пробные кредиты"
        FUND = "fund", "Пополнение"
        HOLD = "hold", "Резерв"
        SPEND = "spend", "Разбор выполнен"
        RETURN = "return", "Возврат"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    reference = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    payment_tiyin = models.PositiveBigIntegerField(null=True)
    amount = models.IntegerField()
    period = models.DateField()
    agent = models.CharField(max_length=24, blank=True)
    run = models.ForeignKey(
        AssistantRun, null=True, on_delete=models.PROTECT, related_name="entries"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "reference"], name="crm_credit_entry_once"
            ),
            models.UniqueConstraint(
                fields=["reference"],
                condition=models.Q(kind="fund"),
                name="crm_payment_once",
            ),
        ]
        indexes = [models.Index(fields=["organization", "period"])]


class AIControl(models.Model):
    """Единственная строка для короткой транзакции денежного резерва платформы."""

    stopped = models.BooleanField(default=False)
    review_days = models.JSONField(default=list, blank=True)


class UsageAttempt(models.Model):
    run = models.ForeignKey(
        AssistantRun, on_delete=models.PROTECT, related_name="usage"
    )
    stage = models.CharField(max_length=15)
    attempt = models.PositiveIntegerField()
    provider = models.CharField(max_length=32)
    model = models.CharField(max_length=120)
    request_id = models.CharField(max_length=200, blank=True)
    state = models.CharField(max_length=15, default="pending", db_index=True)
    input_tokens = models.PositiveIntegerField(null=True)
    cached_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    seconds = models.PositiveIntegerField(default=0)
    profile = models.CharField(max_length=48, default="system", db_index=True)
    account = models.CharField(max_length=48, default="legacy", db_index=True)
    bounded = models.BooleanField(default=False)
    ceiling = models.PositiveBigIntegerField()
    cost = models.PositiveBigIntegerField(null=True)
    trial = models.BooleanField(default=False)
    day = models.DateField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True)
    evidence = models.CharField(max_length=120, blank=True)
    corrections = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["run", "stage", "attempt"], name="crm_ai_stage_once"
            )
        ]


class ReviewRequest(models.Model):
    """Одна ожидающая серия сообщений на обращение, без копирования переписки."""

    lead = models.OneToOneField(
        Lead, on_delete=models.CASCADE, primary_key=True, related_name="review_request"
    )
    message = models.ForeignKey("crm.Message", on_delete=models.CASCADE)
    settings_version = models.PositiveIntegerField()
    route_version = models.PositiveIntegerField(default=0)
    lead_version = models.PositiveIntegerField()
    due = models.DateTimeField(db_index=True)
