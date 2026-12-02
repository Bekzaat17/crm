from django.core.management.base import BaseCommand

from crm.retention import purge


class Command(BaseCommand):
    help = "Удалить устаревшие записи очередей, уведомлений, счётчиков и сессий."

    def handle(self, *args, **options):
        for name, count in purge().items():
            self.stdout.write(f"{name}: {count}")
