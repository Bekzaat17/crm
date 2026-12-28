import json
import os
from io import StringIO
from unittest.mock import patch

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings

from crm.models import Invitation, Membership, Organization, PipelineStage, User
from crm.notifications.dispatch import dispatch_all
from crm.sales.pipeline import DEFAULT_STAGES
from crm.sales.sources import DEFAULT_SOURCES

PASSWORD = "Granite-Harbor-6153!"


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PlatformTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="platform@example.test", password=PASSWORD, name="Платформа"
        )
        self.client.force_login(self.admin)

    def post(self, path, data, client=None):
        return (client or self.client).post(
            f"/api/{path}/", data=json.dumps(data), content_type="application/json"
        )

    def test_manage_company(self):
        from crm.notifications.models import OutboundMessage

        self.post(
            "platform/companies", {"name": "Центр", "owner_email": "test@example.test"}
        )
        org = Organization.objects.get()
        path = f"platform/companies/{org.pk}"
        other = Client()
        other.force_login(
            User.objects.create_user(
                email="staff@example.test", password=PASSWORD, name="Сотрудник"
            )
        )
        rename = {"name": " Новый ", "previous_name": org.name}
        self.assertEqual(self.post(path + "/rename", rename, other).status_code, 403)
        self.assertEqual(
            self.post(path + "/delete", {"confirmation": org.name}, other).status_code,
            403,
        )
        self.assertEqual(self.post(path + "/rename", rename).status_code, 200)
        self.assertTrue(org.audit_events.filter(action="organization.renamed").exists())
        self.assertEqual(self.post(path + "/rename", rename).status_code, 409)
        self.assertEqual(
            self.post(path + "/delete", {"confirmation": org.name}).status_code, 400
        )
        self.post("platform/companies", {"name": "Другой"})
        self.assertEqual(
            self.post(path + "/delete", {"confirmation": "Новый"}).status_code, 200
        )
        self.assertEqual(Organization.objects.get().name, "Другой")
        self.assertFalse(Invitation.objects.exists())
        self.assertTrue(
            OutboundMessage.objects.filter(status="cancelled", body="").exists()
        )

    def test_preserve_company_with_clients(self):
        from crm.sales.models import Client as Customer

        self.post("platform/companies", {"name": "Центр"})
        org = Organization.objects.get()
        Customer.objects.create(organization=org, created_by=self.admin, name="Тест")
        response = self.post(
            f"platform/companies/{org.pk}/delete", {"confirmation": org.name}
        )
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Customer.objects.exists())

    def test_registration_endpoints_are_gone(self):
        self.assertEqual(self.post("auth/register", {}).status_code, 404)
        self.assertEqual(self.post("auth/verify", {}).status_code, 404)

    def test_only_platform_admin_creates_companies(self):
        user = User.objects.create_user(
            email="owner@example.test", password=PASSWORD, name="Владелец"
        )
        other = Client()
        other.force_login(user)
        response = self.post("platform/companies", {"name": "Центр"}, other)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(other.get("/api/platform/companies/").status_code, 403)
        self.assertFalse(Organization.objects.exists())

    def test_admin_owns_company_without_owner_email(self):
        response = self.post("platform/companies", {"name": "Первый центр"})
        self.assertEqual(response.status_code, 201, response.content)
        org = Organization.objects.get()
        self.assertEqual(Membership.objects.get(organization=org).role, "owner")
        stages = PipelineStage.objects.filter(organization=org).order_by("position")
        self.assertEqual(
            list(stages.values_list("name", flat=True)),
            [name for name, _, _ in DEFAULT_STAGES],
        )
        self.assertEqual(
            org.lead_sources.filter(is_active=True).count(), len(DEFAULT_SOURCES)
        )
        self.assertEqual(org.scenarios.filter(enabled=True).count(), 5)
        self.assertEqual(org.branches.count(), 1)
        listed = self.client.get("/api/platform/companies/").json()["items"]
        self.assertEqual(listed[0]["owner"]["state"], "active")

    def test_owner_invitation_flow(self):
        response = self.post(
            "platform/companies",
            {"name": "Центр", "owner_email": "Owner@Example.test"},
        )
        org = Organization.objects.get(pk=response.json()["id"])
        self.assertFalse(Membership.objects.filter(organization=org).exists())
        invitation = Invitation.objects.get(organization=org)
        self.assertEqual(
            (invitation.role, invitation.email), ("owner", "owner@example.test")
        )
        dispatch_all()
        token = mail.outbox[-1].body.split("token=")[1].split()[0]
        guest = Client()
        accepted = self.post(
            "invitations/accept",
            {"token": token, "name": "Владелец", "password": PASSWORD},
            guest,
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        owner = Membership.objects.get(organization=org)
        self.assertEqual(
            (owner.role, owner.user.email), ("owner", "owner@example.test")
        )
        again = self.post(
            f"platform/companies/{org.id}/owner-invitation",
            {"owner_email": "second@example.test"},
        )
        self.assertEqual(again.status_code, 409)

    def test_change_owner_email_and_cancel_pending_transfer(self):
        org = self.post("platform/companies", {"name": "Первая"}).json()
        path = f"platform/companies/{org['id']}/rename"

        def update(previous, email):
            return self.post(
                path,
                dict(
                    previous_name="Первая",
                    name="Первая",
                    previous_owner=previous,
                    owner_email=email,
                ),
            )

        def owner():
            return self.client.get("/api/platform/companies/").json()["items"][0][
                "owner"
            ]

        self.assertEqual(update(org["owner"], "typo@example.test").status_code, 200)
        dispatch_all()
        token = mail.outbox[-1].body.split("token=")[1].split()[0]
        self.assertEqual(owner()["pending_email"], "typo@example.test")
        self.assertEqual(update(org["owner"], "stale@example.test").status_code, 409)
        self.assertEqual(update(owner(), self.admin.email).status_code, 200)
        self.assertEqual(
            self.post("invitations/accept", {"token": token}, Client()).status_code, 404
        )
        self.assertEqual(update(owner(), "new@example.test").status_code, 200)
        self.assertEqual(owner()["email"], self.admin.email)
        dispatch_all()
        token = mail.outbox[-1].body.split("token=")[1].split()[0]
        accepted = self.post(
            "invitations/accept",
            {"token": token, "name": "Новый", "password": PASSWORD},
            Client(),
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(owner()["email"], "new@example.test")
        self.assertEqual(Membership.objects.get(user=self.admin).role, "admin")
        self.assertEqual(Membership.objects.filter(role="owner").count(), 1)
        self.assertEqual(
            Organization.objects.get()
            .audit_events.filter(action="ownership.transferred")
            .count(),
            1,
        )

    def test_change_invited_email_and_name_together(self):
        org = self.post(
            "platform/companies", {"name": "Первая", "owner_email": "old@example.test"}
        ).json()
        result = self.post(
            f"platform/companies/{org['id']}/rename",
            dict(
                previous_name="Первая",
                name="Новая",
                previous_owner=org["owner"],
                owner_email="correct@example.test",
            ),
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(Organization.objects.get().name, "Новая")
        self.assertEqual(
            Invitation.objects.get(revoked_at__isnull=True).email,
            "correct@example.test",
        )

    def test_platform_admin_has_no_access_to_foreign_company_data(self):
        response = self.post(
            "platform/companies", {"name": "Центр", "owner_email": "o@example.test"}
        )
        org_id = response.json()["id"]
        self.assertEqual(
            self.client.get(f"/api/organizations/{org_id}/").status_code, 404
        )

    def test_company_creation_is_atomic(self):
        with patch(
            "crm.platform_admin.services.prepare_company",
            side_effect=RuntimeError("test"),
        ):
            with self.assertRaises(RuntimeError):
                self.post("platform/companies", {"name": "Центр"})
        self.assertFalse(Organization.objects.exists())

    def test_session_marks_platform_admin(self):
        user = self.client.get("/api/auth/session/").json()["user"]
        self.assertTrue(user["is_platform_admin"])


class EnsureSuperuserTests(TestCase):
    def run_command(self, env, *args):
        with patch.dict(os.environ, env, clear=False):
            call_command("ensure_superuser", *args, stdout=StringIO())

    def test_creates_and_keeps_password_unless_reset(self):
        env = {
            "CRM_SUPERUSER_EMAIL": "Admin@Example.test",
            "CRM_SUPERUSER_PASSWORD": PASSWORD,
        }
        self.run_command(env)
        user = User.objects.get(email="admin@example.test")
        self.assertTrue(user.is_superuser and user.check_password(PASSWORD))
        new = "Copper-Meadow-8274!"
        self.run_command({**env, "CRM_SUPERUSER_PASSWORD": new})
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))
        self.run_command({**env, "CRM_SUPERUSER_PASSWORD": new}, "--reset-password")
        user.refresh_from_db()
        self.assertTrue(user.check_password(new))

    def test_rejects_missing_or_weak_password(self):
        with self.assertRaises(CommandError):
            self.run_command({"CRM_SUPERUSER_EMAIL": "", "CRM_SUPERUSER_PASSWORD": ""})
        with self.assertRaises(CommandError):
            self.run_command(
                {
                    "CRM_SUPERUSER_EMAIL": "a@example.test",
                    "CRM_SUPERUSER_PASSWORD": "123",
                }
            )
