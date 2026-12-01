import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from crm.channels.models import ChannelAccount
from crm.channels.providers import kit_for
from crm.channels.services import accept
from crm.notifications.telegram import TelegramError


class Command(BaseCommand):
    help = (
        "Забирает сообщения Telegram-ботов компаний через getUpdates — для "
        "локальной разработки без HTTPS. В рабочем окружении используется вебхук."
    )

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        try:
            while True:
                close_old_connections()
                for account in ChannelAccount.objects.filter(
                    provider=ChannelAccount.Provider.TELEGRAM, is_active=True
                ):
                    self.poll(account)
                if options["once"]:
                    break
                time.sleep(2)
        except KeyboardInterrupt:
            return

    def poll(self, account):
        kit = kit_for(account)
        try:
            updates = kit.transport.get_updates(account.poll_offset, timeout=0)
        except TelegramError as exc:
            ChannelAccount.objects.filter(pk=account.pk).update(last_error=exc.code)
            return
        for update in updates or []:
            for item in kit.parse(update):
                accept(account, item)
            # Смещение сохраняется после каждого обновления: сбой не повторит
            # уже принятое (а повтор и так не создаёт дублей).
            account.poll_offset = int(update.get("update_id", 0)) + 1
            ChannelAccount.objects.filter(pk=account.pk).update(
                poll_offset=account.poll_offset
            )
