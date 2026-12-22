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
        parser.add_argument(
            "--queue",
            choices=("all", "events", "ai", "replies", "integrations", "monitor"),
            default="all",
        )

    def handle(self, *args, **options):
        from crm.assistant.models import AssistantRun
        from crm.channels.models import ChannelDelivery
        from crm.core.outbox import rotate_companies
        from crm.events.models import EventDelivery
        from crm.integrations.models import AdmissionTransfer

        with rotate_companies(
            {
                AssistantRun: "organization_id",
                ChannelDelivery: "account__organization_id",
                EventDelivery: "event__organization_id",
                AdmissionTransfer: "center__organization_id",
            }
        ):
            self.run(options)

    def run(self, options):
        next_reminders = next_purge = 0.0
        mode = options["queue"]
        actions = {
            "events": [process_event, dispatch_one],
            "ai": [process_assistant],
            "replies": [deliver_reply],
            "integrations": [deliver_one],
        }
        handlers = (
            [deliver_reply, process_event, deliver_one, dispatch_one, process_assistant]
            if mode == "all"
            else actions.get(mode, [])
        )
        try:
            while True:
                close_old_connections()
                tick = time.monotonic()
                if tick >= next_reminders:
                    if mode in ("all", "events"):
                        schedule_reminders()
                        scan_scenarios()
                    if mode == "monitor":
                        from django.db import connection

                        from crm.channels.pairing import monitor

                        if connection.vendor == "postgresql" and not options["once"]:
                            return monitor(continuous=True)
                        monitor()
                    next_reminders = (
                        tick if mode == "monitor" else time.monotonic()
                    ) + REMINDER_INTERVAL
                # Один проход (--once, например по cron) не чистит: для этого
                # есть purge_expired, иначе очистка шла бы при каждом запуске.
                if (
                    mode in ("all", "events")
                    and not options["once"]
                    and time.monotonic() >= next_purge
                ):
                    purge()
                    next_purge = time.monotonic() + PURGE_INTERVAL
                busy = False
                for action in handlers:
                    busy = action() or busy
                if options["once"]:
                    break
                if not busy:
                    time.sleep(2)
        except KeyboardInterrupt:
            return
