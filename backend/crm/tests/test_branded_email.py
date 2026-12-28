from html import escape

from django.core import mail
from django.test import TestCase, override_settings

from crm.core.mail import LinkEmail, default_mailer
from crm.notifications.dispatch import dispatch_all
from crm.notifications.models import OutboundMessage


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    FRONTEND_URL="https://crm.example.test",
)
class BrandedMailTests(TestCase):
    def test_plain_and_html_links_match_and_text_is_escaped(self):
        for kind, label in [
            ("invite", "Принять приглашение"),
            ("reset", "Задать новый пароль"),
        ]:
            msg = LinkEmail(
                to="guest@example.test",
                subject="Тест",
                message="Центр <script> & Альфа",
                page=kind,
                params=dict(uid="demo", token="synthetic"),
                key=kind,
            )
            default_mailer().send(msg)
            self.assertNotIn(
                "synthetic", OutboundMessage.objects.get(dedup_key=kind).body
            )
            dispatch_all()
            letter = mail.outbox[-1]
            self.assertEqual(letter.body, msg.body)
            html, mime = letter.alternatives[0]
            self.assertEqual(mime, "text/html")
            self.assertIn(label, html)
            self.assertIn('src="https://crm.example.test/logo.png"', html)
            self.assertIn(f'href="{escape(msg.url)}"', html)
            self.assertNotIn("<script>", html)
            self.assertEqual(OutboundMessage.objects.get(dedup_key=kind).body, "")
