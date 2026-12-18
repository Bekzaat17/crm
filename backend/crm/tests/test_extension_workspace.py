from datetime import timedelta

from django.utils import timezone

from crm.models import ExtensionToken, FollowUpTask, Lead, Message
from crm.tests.test_conversations import ImportFixtures, message


class WorkspaceTests(ImportFixtures):
    def setUp(self):
        super().setUp()
        self.chat = dict(source="whatsapp", external_id="77000000000@c.us", title="Чат")
        self.ref = dict(**self.chat, lead_id=str(self.lead_record.id))
        ExtensionToken.objects.update(workspace=True)
        self.assertEqual(self.call("conversations/track", self.ref).status_code, 200)

    def action(self, action="read", **fields):
        return self.call(
            "workspace",
            {
                **self.ref,
                "action": action,
                "version": self.lead_record.version,
                **fields,
            },
        )

    def test_access(self):
        self.assertEqual(self.action().status_code, 200)
        self.assertEqual(self.action(lead_id=str(self.lead().id)).status_code, 409)
        self.assertEqual(self.action("edit", version=0).status_code, 409)
        self.assertEqual(
            self.action("edit", stage=self.stage("Отказ")).status_code, 400
        )
        self.assertEqual(
            self.action(
                "edit", stage=self.stage("Связались", self.foreign)
            ).status_code,
            404,
        )
        ExtensionToken.objects.update(workspace=False)
        self.assertEqual(self.action().status_code, 403)

    def test_create_inquiry(self):
        data = {
            **self.chat,
            "external_id": "77000000001@c.us",
            "phone": "87000000001",
            "caller_name": "Родственник",
            "relationship": "Мать",
            "patient_name": "Пациент",
            "language": "kk",
            "contact_target": "caller",
            "preferred_channel": "whatsapp",
        }
        self.assertEqual(
            self.call(
                "inquiries", {**data, "branch_id": str(self.foreign_branch.pk)}
            ).status_code,
            400,
        )
        response = self.call("inquiries", data)
        self.assertEqual(response.status_code, 201, response.content)
        lead = Lead.objects.get(id=response.json()["lead"]["id"])
        self.assertEqual(
            (lead.language, lead.contact_target, lead.caller.name, lead.client.phone),
            ("kk", "caller", "Родственник", ""),
        )
        self.assertEqual(self.call("inquiries", data).status_code, 409)

    def test_task_cancel_and_restore(self):
        due = (timezone.now() - timedelta(minutes=2)).isoformat()
        result = self.action("task", kind="call", due_at=due).json()
        t = result["tasks"][0]
        self.assertTrue(t["overdue"])
        self.assertEqual(
            self.action("cancel", task_id=t["id"], task_version=0).status_code, 409
        )
        result = self.action(
            "cancel", task_id=t["id"], task_version=t["version"]
        ).json()
        self.assertEqual(result["tasks"], [])
        for status, count in (
            ("cancelled", 1),
            ("overdue", 0),
            ("open", 0),
            ("completed", 0),
        ):
            self.assertEqual(
                self.client.get(
                    f"/api/{self.url('tasks')}/", {"status": status}
                ).json()["total"],
                count,
            )
        c = result["cancelled"][0]
        result = self.action(
            "restore", task_id=c["id"], task_version=c["version"]
        ).json()
        self.assertTrue(result["tasks"][0]["overdue"])
        self.assertEqual(
            self.action(
                "complete", task_id=c["id"], task_version=result["tasks"][0]["version"]
            ).json()["total"],
            0,
        )

    def test_cross_card_task(self):
        other = FollowUpTask.objects.create(
            lead=self.lead(), title="Другое", due_at=timezone.now()
        )
        self.assertEqual(
            self.action(
                "cancel", task_id=str(other.pk), task_version=other.version
            ).status_code,
            404,
        )

    def test_stop_and_resume(self):
        self.call("conversations/untrack", self.chat)
        self.assertEqual(self.action("comment", text="Тест").status_code, 409)
        payload = self.payload(
            [message("Привет")], external_id=self.chat["external_id"]
        )
        self.assertEqual(self.call("imports", payload).status_code, 409)
        self.assertFalse(Message.objects.exists())
        self.call("conversations/track", self.ref)
        self.assertEqual(self.call("imports", payload).status_code, 201)

    def test_reply_and_history(self):
        deadline = (timezone.now() + timedelta(days=2)).isoformat()
        self.assertEqual(
            self.action("edit", queue="deferred", next_contact_at=deadline).status_code,
            200,
        )
        msg = message("Добрый день", external_id="new")
        self.call("imports", self.payload([msg], external_id=self.chat["external_id"]))
        card = self.action().json()["lead"]
        self.assertTrue(card["awaiting_reply_since"])
        self.assertFalse(card["deferred_until"])
        self.call(
            "imports",
            self.payload(
                [message("Ранее", "out", external_id="prev"), msg],
                external_id=self.chat["external_id"],
            ),
        )
        self.assertTrue(self.action().json()["lead"]["awaiting_reply_since"])

    def test_hidden_is_personal(self):
        client = self.client_record

        def hide(hidden):
            return self.post(
                self.url(f"clients/{client.pk}"),
                dict(hidden=hidden, version=client.version),
            )

        def count(hidden=0):
            return self.client.get(
                f"/api/{self.url('clients')}/", dict(hidden=hidden)
            ).json()["total"]

        self.assertTrue(hide(True).json()["hidden"])
        self.assertEqual((count(), count(1)), (0, 1))
        self.client.force_login(self.manager)
        self.assertEqual((count(), count(1)), (1, 0))
        self.client.force_login(self.owner)
        self.assertFalse(hide(False).json()["hidden"])
        self.assertEqual(count(), 1)
