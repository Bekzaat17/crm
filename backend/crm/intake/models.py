import uuid

from django.db import models

from crm.accounts.models import User
from crm.organizations.models import Branch, Membership, Organization
from crm.sales.models import Lead


class DistributionRule(models.Model):
    """Как компания раздаёт новые заявки менеджерам."""

    class Mode(models.TextChoices):
        MANUAL = "manual", "Вручную: заявку берёт тот, кто её принял"
        ROUND_ROBIN = "round_robin", "По очереди"
        LEAST_LOADED = "least_loaded", "Менее загруженному"

    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    mode = models.CharField(max_length=20, choices=Mode.choices, default=Mode.MANUAL)
    participants = models.ManyToManyField(Membership, blank=True, related_name="+")
    # Сколько заявок роздано: номер очередной выдачи для DistributionTurn.
    handed_out = models.PositiveBigIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(mode__in=["manual", "round_robin", "least_loaded"]),
                name="crm_valid_distribution_mode",
            )
        ]


class DistributionTurn(models.Model):
    """Номер последней выдачи сотруднику. По очереди заявку получает тот,
    кто дольше всех её не получал, — честно и для общей очереди, и для
    очереди филиала, где участвует только часть сотрудников."""

    rule = models.ForeignKey(
        DistributionRule, on_delete=models.CASCADE, related_name="turns"
    )
    member = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="+")
    number = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "member"], name="crm_unique_distribution_turn"
            )
        ]


class WebForm(models.Model):
    """Форма заявки на сайте центра.

    Ключ формы публичный — он виден в коде сайта и не даёт доступа к данным.
    Защита: отключение формы, смена ключа, лимиты частоты и ловушка для ботов.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="web_forms"
    )
    name = models.CharField(max_length=120)
    public_key = models.CharField(max_length=64, unique=True)
    source = models.CharField(max_length=120, blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)


class LeadAttribution(models.Model):
    """Откуда пришла заявка с сайта: форма, страница и UTM-метки."""

    lead = models.OneToOneField(
        Lead, on_delete=models.CASCADE, primary_key=True, related_name="attribution"
    )
    form = models.ForeignKey(
        WebForm, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    phone_digits = models.CharField(max_length=20, db_index=True)
    page = models.CharField(max_length=500, blank=True)
    utm_source = models.CharField(max_length=120, blank=True)
    utm_medium = models.CharField(max_length=120, blank=True)
    utm_campaign = models.CharField(max_length=200, blank=True)
    utm_content = models.CharField(max_length=200, blank=True)
    utm_term = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
