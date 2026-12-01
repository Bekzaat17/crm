from datetime import timedelta

from django.utils import timezone

from crm.core.errors import ApiError
from crm.models import FollowUpTask, Lead, LeadActivity, LeadSource
from crm.sales import services, sources
from crm.tests.test_sales import SalesFixtures
from crm.work import services as work


class RehabProfileTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.mother = services.create_contact(
            self.owner,
            self.org.id,
            self.client_record.id,
            {"name": "Тестовая мать", "relationship": "Мать"},
        )

    def get(self, tail):
        return self.client.get(f"/api/{self.url(tail)}/")

    def test_new_lead_keeps_rehab_profile(self):
        lead = self.lead(
            source=" instagram ",
            caller_id=str(self.mother.id),
            addiction="alcohol",
            readiness="unaware",
            urgent=True,
        )
        data = self.get(f"leads/{lead.id}").json()
        self.assertEqual(data["source"], "Instagram")
        self.assertEqual(
            (data["caller_name"], data["caller_relationship"]),
            ("Тестовая мать", "Мать"),
        )
        self.assertEqual(
            (data["addiction_label"], data["readiness_label"], data["urgent"]),
            ("Алкоголь", "Не знает об обращении", True),
        )
        self.assertEqual(
            data["client_contacts"],
            [
                {
                    "id": str(self.mother.id),
                    "name": "Тестовая мать",
                    "relationship": "Мать",
                }
            ],
        )

    def test_source_must_come_from_company_directory(self):
        with self.assertRaisesMessage(ApiError, "из списка компании"):
            self.lead(source="Неизвестный канал")
        foreign = LeadSource.objects.create(organization=self.foreign, name="Чужой")
        with self.assertRaises(ApiError):
            self.lead(source=foreign.name)

    def test_archived_source_stays_on_existing_lead(self):
        lead = self.lead(source="2ГИС")
        source = LeadSource.objects.get(organization=self.org, name="2ГИС")
        sources.set_source_active(self.owner, self.org.id, source.id, False)
        response = self.post(
            self.url(f"leads/{lead.id}"),
            {"version": lead.version, "source": "2ГИС", "title": "Новое название"},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["source"], "2ГИС")
        refused = self.post(
            self.url(f"leads/{lead.id}"),
            {"version": lead.version + 1, "source": "2гис "},
        )
        self.assertEqual(refused.status_code, 200)
        self.assertEqual(Lead.objects.get(pk=lead.pk).source, "2ГИС")

    def test_caller_must_belong_to_the_same_client(self):
        other = services.create_client(self.owner, self.org.id, {"name": "Другой"})
        stranger = services.create_contact(
            self.owner,
            self.org.id,
            other.id,
            {"name": "Чужой брат", "relationship": "Брат"},
        )
        with self.assertRaisesMessage(ApiError, "не найдено в карточке"):
            self.lead(caller_id=str(stranger.id))

    def test_profile_changes_are_recorded_and_validated(self):
        lead = self.lead()
        response = self.post(
            self.url(f"leads/{lead.id}"),
            {
                "version": 1,
                "caller_id": str(self.mother.id),
                "readiness": "doubts",
                "urgent": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        history = LeadActivity.objects.filter(lead=lead, kind="changed").get().text
        for line in (
            "Обращается: Тестовая мать (Мать)",
            "Готовность пациента: Сомневается",
            "Отмечено как срочное",
        ):
            self.assertIn(line, history)
        for bad in ({"addiction": "coffee"}, {"urgent": "yes"}):
            response = self.post(self.url(f"leads/{lead.id}"), {"version": 2, **bad})
            self.assertEqual(response.status_code, 400)

    def test_deleted_contact_is_no_longer_the_caller(self):
        lead = self.lead(caller_id=str(self.mother.id))
        services.delete_contact(
            self.owner, self.org.id, self.client_record.id, self.mother.id
        )
        lead.refresh_from_db()
        self.assertIsNone(lead.caller_id)

    def test_metadata_lists_sources_and_choices(self):
        meta = self.get("pipeline").json()
        self.assertIn("Рекомендация выпускника", meta["sources"])
        self.assertIn({"value": "drugs", "label": "Наркотики"}, meta["addictions"])
        self.assertNotIn("", [c["value"] for c in meta["readiness"]])
        visit = next(k for k in meta["task_kinds"] if k["value"] == "visit")
        self.assertTrue(visit["needs_location"])


class LeadSourceSettingsTests(SalesFixtures):
    def test_manager_cannot_manage_sources(self):
        self.client.force_login(self.manager)
        self.assertEqual(
            self.post(self.url("sources"), {"name": "Сарафан"}).status_code, 403
        )
        self.assertEqual(
            self.client.get(f"/api/{self.url('sources')}/").status_code, 403
        )

    def test_create_rename_archive_and_restore(self):
        created = self.post(self.url("sources"), {"name": "Сарафанное радио"})
        self.assertEqual(created.status_code, 201)
        duplicate = self.post(self.url("sources"), {"name": "сарафанное радио"})
        self.assertEqual(duplicate.status_code, 409)
        source = created.json()
        renamed = self.post(
            self.url(f"sources/{source['id']}"),
            {"name": "Сарафан", "version": source["version"]},
        )
        self.assertEqual(renamed.json()["name"], "Сарафан")
        self.post(self.url(f"sources/{source['id']}/archive"), {})
        self.post(self.url("sources"), {"name": "Сарафан"})
        conflict = self.post(self.url(f"sources/{source['id']}/restore"), {})
        self.assertEqual(conflict.status_code, 409)

    def test_foreign_source_is_not_found(self):
        foreign = LeadSource.objects.create(organization=self.foreign, name="Чужой")
        response = self.post(
            self.url(f"sources/{foreign.id}"), {"name": "Взлом", "version": 1}
        )
        self.assertEqual(response.status_code, 404)


class TaskKindTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.lead_record = self.lead()
        self.due = (timezone.now() + timedelta(days=1)).isoformat()

    def add(self, **data):
        return self.post(
            self.url(f"leads/{self.lead_record.id}/tasks"), {"due_at": self.due, **data}
        )

    def test_kind_gives_default_title(self):
        task = self.add(kind="call").json()
        self.assertEqual((task["title"], task["kind_label"]), ("Позвонить", "Звонок"))
        self.assertEqual(self.add(kind="other").status_code, 400)
        self.assertEqual(self.add(kind="party").status_code, 400)

    def test_visit_requires_address(self):
        self.assertEqual(self.add(kind="visit").status_code, 400)
        task = self.add(kind="visit", location="Тестовый адрес, 1", team="Мотиватор")
        self.assertEqual(task.status_code, 201, task.content)
        saved = FollowUpTask.objects.get()
        self.assertEqual(
            (saved.title, saved.location, saved.team),
            ("Выезд за пациентом", "Тестовый адрес, 1", "Мотиватор"),
        )
        with self.assertRaisesMessage(ApiError, "укажите адрес"):
            work.update_task(
                self.owner,
                self.org.id,
                saved.id,
                {"version": saved.version, "location": ""},
            )

    def test_tasks_filter_by_kind(self):
        self.add(kind="call")
        self.add(kind="visit", location="Тестовый адрес")
        items = self.client.get(
            f"/api/{self.url('tasks')}/?status=open&kind=visit"
        ).json()["items"]
        self.assertEqual([t["kind"] for t in items], ["visit"])
        bad = self.client.get(f"/api/{self.url('tasks')}/?kind=party")
        self.assertEqual(bad.status_code, 400)
