from django.core.management.base import BaseCommand, CommandError

from crm.assistant import semantic
from crm.assistant.models import AssistantSettings


class Command(BaseCommand):
    help = "Пересчитать недостающие векторы E5 опубликованных материалов."

    def handle(self, **options):
        if not semantic.installed() or semantic.load() is None:
            raise CommandError("Установите E5.")
        for org, version in AssistantSettings.objects.values_list(
            "pk", "version"
        ).iterator():
            semantic.publish(org, version)
