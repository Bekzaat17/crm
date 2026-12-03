import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from crm.assistant.worker import process_one as process_assistant
from crm.automation.engine import scan_scenarios
from crm.channels.worker import deliver_one as deliver_reply
from crm.events.worker import process_one as process_event
from crm.integrations.delivery import deliver_one
from crm.notifications.dispatch import dispatch_one
from crm.notifications.reminders import schedule_reminders
from crm.retention import purge

REMINDER_INTERVAL = 60
PURGE_INTERVAL = 24 * 3600


class Command(BaseCommand):
    help = (
        "Фоновый исполнитель: события, передачи в RehubPro, очередь "
        "сообщений, ответы в мессенджеры, напоминания, сценарии, ИИ-помощник "
        "и очистка устаревших записей раз в сутки (кроме --once). Запускать "
        "отдельным процессом под supervisor."
    )

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        next_reminders = next_purge = 0.0
        try:
            while True:
                close_old_connections()
                if time.monotonic() >= next_reminders:
                    schedule_reminders()
                    scan_scenarios()
                    next_reminders = time.monotonic() + REMINDER_INTERVAL
                # Один проход (--once, например по cron) не чистит: для этого
                # есть purge_expired, иначе очистка шла бы при каждом запуске.
                if not options["once"] and time.monotonic() >= next_purge:
                    purge()
                    next_purge = time.monotonic() + PURGE_INTERVAL
                busy = process_event()
                busy = deliver_one() or busy
                busy = dispatch_one() or busy
                busy = process_assistant() or busy
                busy = deliver_reply() or busy
                if options["once"]:
                    break
                if not busy:
                    time.sleep(2)
        except KeyboardInterrupt:
            return
