from types import SimpleNamespace
from unittest.mock import patch

from contacts.models.phone_number import PhoneNumber
from django.test import TestCase
from notifications.services import waha_queue_service as service


class Consent(TestCase):
    def test_inactive_or_missing_phone(self):
        first, second = "77000000001", "77000000002"
        PhoneNumber.objects.create(number=first, is_active=False)
        for n in (first, second):
            service.WahaQueueService.add(n, "Тест")
        with (
            patch.object(service.time, "sleep"),
            patch.object(
                service.timezone, "localtime", return_value=SimpleNamespace(hour=12)
            ),
            patch.object(
                service.WhatsAppService, "send_message", return_value=True
            ) as send,
        ):
            service.WahaQueueService.process_queue()
            send.assert_not_called()
            print("INACTIVE AND MISSING SENT", send.call_count, flush=True)
