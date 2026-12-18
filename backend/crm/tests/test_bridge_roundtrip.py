"""Запускать с --settings=crm.tests.bridge_settings: обе стороны без имитации сохранения Resident."""

import unittest
from datetime import timedelta
from unittest.mock import patch

from django.apps import apps
from django.test import Client
from django.utils import timezone

from crm.integrations import delivery, services
from crm.integrations.transport import Reply
from crm.models import AdmissionTransfer
from crm.tests.test_delivery import DeliveryFixtures


@unittest.skipUnless(apps.is_installed("crm_bridge"), "Изолированный сквозной набор")
class RoundtripTests(DeliveryFixtures):
    def test_lost_response_replay_creates_one_real_resident(self):
        from crm_bridge.models import AdmissionReceipt, CrmCredential
        from crm_bridge.services.admission_service import token_hash
        from residents.models import Resident

        CrmCredential.objects.create(
            company_id=self.org.id,
            connection_id=self.center.id,
            token_hash=token_hash("synthetic-key"),
            expires_at=timezone.now() + timedelta(days=1),
        )
        receiver = Client(enforce_csrf_checks=True)

        class Loopback:
            calls = 0

            def request(self, domain, key, path, payload=None, operation_id=""):
                if payload is None:
                    response = receiver.get(path, HTTP_AUTHORIZATION=f"Bearer {key}")
                    return Reply(response.status_code, response.json())
                self.calls += 1
                response = receiver.post(
                    path,
                    data=payload,
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Bearer {key}",
                    HTTP_IDEMPOTENCY_KEY=operation_id,
                )
                if self.calls == 1:
                    assert response.status_code == 201, response.content
                    raise TimeoutError("Ответ потерян после commit")
                return Reply(response.status_code, response.json())

        transport = Loopback()
        from contacts.models.phone_number import PhoneNumber
        from references.models import DependencyType
        from soza.models.soza_profile import SozaProfile

        DependencyType.objects.create(code="F10", name="Алкогольная зависимость")
        DependencyType.objects.create(code="OFF", name="Архив", is_active=False)
        self.client_record.city = "Алматы"
        self.client_record.notes = "Проверенная заметка"
        self.client_record.save()
        for number in range(4):
            relative = self.client_record.contacts.create(
                name=f"Контакт {number}",
                relationship="Родственник",
                phone=f"8 (700) 222 00 0{number}",
            )
        self.lead_record.caller = relative
        self.lead_record.language = "kk"
        self.lead_record.preferred_channel = "whatsapp"
        self.lead_record.contact_target = "caller"
        self.lead_record.addiction = "alcohol"
        self.lead_record.save()
        with patch(
            "licenses.services.license_service.LicenseService.get_status",
            return_value="ok",
        ):
            self.center = services.verify_center(
                self.owner, self.org.id, self.center.id, transport
            )
            self.assertEqual(
                [opt["code"] for opt in self.center.dependency_catalog], ["F10"]
            )
            self.lead_record.refresh_from_db()
            draft = services.draft(self.lead_record)
            data = dict(
                self.data(),
                dependency_codes=["F10"],
                clarify=False,
                resident_note=draft["resident_note"],
                family_note=draft["family_note"],
            )
            job, _ = services.queue_admission(
                self.owner, self.org.id, self.lead_record.id, data
            )
            with patch("contacts.models.phone_number.schedule_sync") as gateway:
                delivery.deliver_one(transport)
                gateway.assert_not_called()
            self.assertEqual(Resident.objects.count(), 1)
            resident = Resident.objects.get()
            self.assertEqual(
                list(resident.dependency_type.values_list("code", flat=True)), ["F10"]
            )
            self.assertEqual(resident.notes, self.client_record.notes)
            self.assertEqual(job.payload["contact"], {"city": "Алматы"})
            self.assertEqual(len(job.payload["relatives"]), 3)
            self.assertEqual(
                job.payload["relatives"][0],
                {"name": "Контакт 3", "phone": "77002220003"},
            )
            self.assertNotIn(self.client_record.phone, str(job.payload))
            self.assertNotIn("WhatsApp", str(job.payload))
            self.assertNotIn("Қазақша", str(job.payload))
            profile = SozaProfile.objects.get(resident=resident)
            self.assertEqual(profile.city, "almaty")
            self.assertEqual(profile.soza, "Контакт 3")
            self.assertEqual(profile.phone.number, "77002220003")
            self.assertEqual(profile.note, "")
            profile.note = "Исправлено в центре"
            profile.save()
            DependencyType.objects.update(is_active=False)
            AdmissionTransfer.objects.filter(pk=job.id).update(
                next_attempt_at=timezone.now()
            )
            delivery.deliver_one(transport)
        job.refresh_from_db()
        self.assertEqual(job.status, "delivered")
        self.assertEqual(Resident.objects.count(), 1)
        self.assertEqual(AdmissionReceipt.objects.count(), 1)
        self.assertEqual(SozaProfile.objects.get().note, "Исправлено в центре")
        self.assertEqual(PhoneNumber.objects.count(), 3)
        self.assertFalse(PhoneNumber.objects.filter(is_active=True).exists())
