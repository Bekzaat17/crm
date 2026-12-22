"""Изолированная проверка маршрутизации. Реальные БД и E5, синтетическая генерация."""

import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4

from crm.assistant import billing, credits, semantic, services, worker
from crm.assistant.factory import KITS
from crm.assistant.models import (
    AssistantRun,
    AssistantSettings,
    ReviewRequest,
    UsageAttempt,
)
from crm.models import Branch, Membership, Organization, User
from crm.sales.models import Client, Lead, PipelineStage
from crm.sales.setup import prepare_company
from crm.tests.test_assistant import ANSWER
from crm.tests.test_auto_assistant import incoming
from django.db import connection, connections
from django.test import TransactionTestCase


class Synthetic:
    def __init__(self, kit, delay):
        self.model = kit.config.model
        self.actual_model = self.model
        self.usage = (2000, 0, 300)
        self.request_id = str(uuid4())
        self.delay = delay

    def complete_json(self, system, prompt, schema):
        time.sleep(self.delay)
        return dict(ANSWER, urgent=False, draft="Проверим", handoff=False)


def missing_usage(adapter, *args):
    adapter.usage = None
    return dict(ANSWER, urgent=False, draft="Проверим", handoff=False)


class Mixed(TransactionTestCase):
    def test_normal(self):
        self.exercise(8, 0.04)

    def test_busy(self):
        self.exercise(1, 0.35)

    def test_slow(self):
        self.exercise(8, 0.35)

    def test_uncertain(self):
        self.exercise(8, 0.35, uncertain=True)

    def exercise(self, cap, delay, uncertain=False):
        if connection.vendor != "postgresql":
            self.skipTest("Нужен PostgreSQL")
        providers = ["ollama", "openai", "anthropic"]
        self.assertTrue(semantic.installed())
        catalog = {
            p: dict(
                provider=p,
                model=f"model-{i}",
                **({"api_key_env": "CRM_AI_PROBE_KEY"} if i else {}),
            )
            for i, p in enumerate(providers)
        }
        kinds = ["analysis", "background", "draft", "quality"]
        policy = dict(
            valid_until="2099-01-01",
            fx=500,
            net_credit=2500000,
            day_cap=10**11,
            company_day=10**9,
            dialog_day=10**8,
            parallel=16,
            multiplier=3,
            call_cap=10**8,
            rates={
                p + "/model-" + str(i): dict(
                    input=250000 * (i + 1), output=2000000 * (i + 1), max_input=16000
                )
                for i, p in enumerate(providers)
            },
            profiles={
                p: dict(
                    account=p,
                    bounded=True,
                    parallel=cap,
                    day_cap=10**10,
                    month_cap=10**11,
                )
                for p in providers
            },
        )
        orgs = [Organization.objects.create(name=f"org{i}") for i in range(100)]
        policy["organizations"] = {
            str(o.pk): list(
                set(
                    [
                        kinds[i % 4],
                        "analysis",
                        "summary",
                        "knowledge",
                        "semantic",
                        "autotask",
                    ]
                )
            )
            for i, o in enumerate(orgs)
        }
        expected = {}
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, CRM_AI_PROBE_KEY="synthetic"))
            stack.enter_context(
                self.settings(
                    CRM_AI={},
                    AI_PROFILES=json.dumps(catalog),
                    AI_POLICY=json.dumps(policy),
                )
            )
            for k in KITS.values():
                stack.enter_context(
                    patch.object(k, "text_model", lambda kit: Synthetic(kit, delay))
                )
            for i, org in enumerate(orgs):
                prepare_company(org)
                user = User.objects.create_user(email=f"test{i}@local.test", name="QA")
                m = Membership.objects.create(user=user, organization=org, role="owner")
                b = Branch.objects.create(organization=org, name="A")
                other = Branch.objects.create(organization=org, name="B")
                lead = Lead.objects.create(
                    organization=org,
                    branch=b,
                    assignee=m,
                    title="test",
                    stage=PipelineStage.objects.filter(
                        organization=org, kind="open"
                    ).first(),
                    client=Client.objects.create(
                        organization=org, created_by=user, name="Тест"
                    ),
                )
                kind = kinds[i % 4]
                base, agent = providers[i % 3], providers[(i + 1) % 3]
                for key, p in [(kind, agent), ("summary", base)]:
                    expected[org.pk, key] = p
                AssistantSettings.objects.create(
                    organization=org,
                    enabled=True,
                    allow_external=True,
                    consultant_enabled=kind == "draft",
                    routing=dict(
                        default=base, overrides={kind: agent}, limits={"company": 40}
                    ),
                    features=dict(
                        summary=True,
                        background=kind == "background",
                        quality=kind == "quality",
                        autotask=True,
                        knowledge=True,
                        semantic=True,
                    ),
                    feature_limits={kind: 15, "summary": 15},
                    knowledge=[
                        dict(
                            title=f"Цена {i}{suffix}",
                            text="Стоимость курса",
                            branch_id=branch,
                        )
                        for suffix, branch in [
                            ("", ""),
                            ("", str(b.pk)),
                            (" X", str(other.pk)),
                        ]
                    ],
                )
                credits.fund(org.pk, 1000, str(org.pk), 250000)
                incoming(lead, "Цена")
                incoming(lead, "Бағасы қанша?")

                def quote(action):
                    return billing.price(
                        services.availability(org.pk, action).kit, action
                    )["credits"]

                op = uuid4()
                if kind != "background":

                    def submit():
                        if kind == "draft":
                            return services.request_chat(
                                user,
                                org.pk,
                                lead.pk,
                                lead.conversations.get(),
                                kind,
                                quote(kind),
                                op,
                            )
                        return services.request_analysis(
                            user, org.pk, lead.pk, kind, quote(kind), op
                        )

                    self.assertEqual(submit().pk, submit().pk)
                services.summary(user, org.pk, quote("summary"), uuid4())

            def drain(_):
                try:
                    from crm.core.outbox import rotate_companies

                    with rotate_companies({AssistantRun: "organization_id"}):
                        return worker.process_all(limit=350)
                finally:
                    connections.close_all()

            if uncertain:
                with patch.object(Synthetic, "complete_json", missing_usage):
                    worker.process_one()
                self.assertEqual(UsageAttempt.objects.get().state, "unknown")
                blocked = UsageAttempt.objects.get().profile
                print("UNKNOWN", blocked)
            start = time.monotonic()
            with ThreadPoolExecutor(max_workers=8) as pool:
                while True:
                    list(pool.map(drain, range(8)))
                    if not AssistantRun.objects.filter(
                        status="retry", last_error="capacity"
                    ).exists():
                        break
                    self.assertLess(time.monotonic() - start, 150)
                    time.sleep(0.25)
            elapsed = time.monotonic() - start
            jobs = AssistantRun.objects.prefetch_related(
                "usage", "entries"
            ).select_related("organization")
            dist = Counter((j.kind, j.status, j.last_error) for j in jobs)
            print(
                "MIXED",
                cap,
                round(elapsed, 2),
                dist,
                "calls",
                UsageAttempt.objects.count(),
                flush=True,
            )
            self.assertEqual(len(jobs), 200)
            self.assertFalse(ReviewRequest.objects.exists())
            for j in jobs:
                p = expected.pop((j.organization_id, j.kind))
                self.assertEqual(j.pricing["profile"], p)
                charges = -sum(e.amount for e in j.entries.all())
                self.assertEqual(
                    [e.amount for e in j.entries.all() if e.kind == "hold"],
                    [-j.credits],
                )
                if not uncertain or p != blocked:
                    self.assertEqual(j.status, "done", j.last_error)
                if j.status == "done":
                    (attempt,) = j.usage.all()
                    self.assertEqual(attempt.model, catalog[p]["model"])
                    self.assertEqual(attempt.profile, p)
                    self.assertEqual(attempt.cost, 550000 * (providers.index(p) + 1))
                    self.assertEqual(charges, [1, 2, 2][providers.index(p)])
                    if j.kind in kinds[:3]:
                        self.assertEqual(
                            j.result["sources"],
                            ["Цена " + j.organization.name[3:] + " (филиал)"],
                        )
                    if j.kind == "background":
                        self.assertEqual(j.lead.follow_up_tasks.count(), 1)
                elif j.usage.filter(state="unknown").exists():
                    self.assertTrue(uncertain)
                    self.assertEqual(charges, j.credits)
                elif j.status == "retry":
                    self.assertEqual(
                        (j.last_error, p, charges),
                        ("reconciliation", blocked, j.credits),
                    )
                    self.assertFalse(j.usage.all())
                else:
                    self.assertEqual(charges, 0)
                    self.assertFalse(j.usage.all())
            self.assertFalse(expected)
            if uncertain:
                self.assertEqual(
                    UsageAttempt.objects.filter(profile=blocked).count(), 1
                )
                self.assertGreater(UsageAttempt.objects.count(), 125)
                from django.core.management import call_command
                from django.utils import timezone

                disputed = UsageAttempt.objects.get(state="unknown")
                self.assertEqual(disputed.run.last_error, "reconciliation")
                call_command(
                    "ai_control",
                    "resolve",
                    attempt=disputed.pk,
                    cost=0,
                    evidence="verified-empty",
                    no_charge=True,
                )
                AssistantRun.objects.filter(status="retry").update(
                    next_attempt_at=timezone.now()
                )
                with ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(drain, range(8)))
                self.assertEqual(
                    AssistantRun.objects.filter(status="done").count(), 199
                )
                self.assertEqual(UsageAttempt.objects.count(), 200)
                self.assertEqual(
                    UsageAttempt.objects.values("run_id").distinct().count(), 200
                )
                self.assertEqual(
                    sum(disputed.run.entries.values_list("amount", flat=True)), 0
                )
                for item in AssistantRun.objects.filter(status="done").prefetch_related(
                    "entries"
                ):
                    expected_spend = [1, 2, 2][providers.index(item.pricing["profile"])]
                    self.assertEqual(
                        -sum(e.amount for e in item.entries.all()), expected_spend
                    )
                print("RESUMED 199 done, 1 no_charge, 0 replays", flush=True)
            else:
                self.assertEqual(UsageAttempt.objects.count(), 200)
