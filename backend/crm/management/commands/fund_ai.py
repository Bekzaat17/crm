from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from crm.assistant.credits import PACKS, fund
from crm.core.errors import ApiError
from crm.organizations.models import Organization


class Command(BaseCommand):
    help = "Начислить подтверждённый пакет ИИ по уникальному номеру оплаты"

    def add_arguments(self, parser):
        parser.add_argument("organization", type=UUID)
        parser.add_argument("amount", type=int, choices=PACKS)
        parser.add_argument("payment")
        parser.add_argument(
            "--net-tiyin",
            type=int,
            required=True,
            help="Чистая сумма платежа в тиынах KZT",
        )

    def handle(self, organization, amount, payment, **kwargs):
        if not Organization.objects.filter(pk=organization).exists():
            raise CommandError("Компания не найдена.")
        try:
            created = fund(organization, amount, payment, kwargs["net_tiyin"])
        except ApiError as exc:
            raise CommandError(exc.message) from exc
        self.stdout.write("Начислено" if created else "Уже начислено")
