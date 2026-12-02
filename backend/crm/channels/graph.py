"""Клиенты Meta Graph API: WhatsApp Business Cloud API и Instagram API.

Хост фиксирован, ключ доступа передаётся заголовком. Ошибки транспорта
заменяются собственным исключением без текста запроса и ключа.
"""

import http.client
import json
import ssl
from typing import Protocol

from django.conf import settings


class GraphError(Exception):
    def __init__(self, status=0, code="network_error"):
        super().__init__(code)
        self.status, self.code = status, code


class WhatsAppTransport(Protocol):
    def send_text(self, phone_number_id: str, to: str, text: str) -> dict: ...

    def send_template(
        self, phone_number_id: str, to: str, name: str, language: str, params: list
    ) -> dict: ...


class InstagramTransport(Protocol):
    def me(self) -> dict: ...

    def send_text(self, to: str, text: str) -> dict: ...


class MetaClient:
    host = ""

    def __init__(self, access_token: str, version: str):
        self._token = access_token
        self.version = version

    def _request(self, method, path, payload=None, timeout=20):
        connection = http.client.HTTPSConnection(
            self.host, timeout=timeout, context=ssl.create_default_context()
        )
        headers = {"Authorization": f"Bearer {self._token}"}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        try:
            connection.request(
                method, f"/{self.version}/{path}", body=body, headers=headers
            )
            response = connection.getresponse()
            data = json.loads(response.read(1_000_000) or b"{}")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise GraphError(code=type(exc).__name__) from None
        finally:
            connection.close()
        if response.status >= 400:
            error = data.get("error", {}) if isinstance(data, dict) else {}
            raise GraphError(
                response.status, f"graph_{error.get('code', response.status)}"
            )
        return data


class GraphApiClient(MetaClient):
    """WhatsApp Business Cloud API."""

    host = "graph.facebook.com"

    def __init__(self, access_token: str, version: str | None = None):
        super().__init__(access_token, version or settings.CRM_WHATSAPP_API_VERSION)

    def _message(self, phone_number_id, to, kind, content):
        return self._request(
            "POST",
            f"{phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": kind,
                kind: content,
            },
        )

    def send_text(self, phone_number_id, to, text):
        return self._message(
            phone_number_id, to, "text", {"preview_url": False, "body": text}
        )

    def send_template(self, phone_number_id, to, name, language, params):
        components = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": value} for value in params],
            }
        ]
        return self._message(
            phone_number_id,
            to,
            "template",
            {
                "name": name,
                "language": {"code": language},
                "components": components if params else [],
            },
        )


class InstagramApiClient(MetaClient):
    """Instagram API с входом через Instagram: сообщения Direct."""

    host = "graph.instagram.com"

    def __init__(self, access_token: str, version: str | None = None):
        super().__init__(access_token, version or settings.CRM_INSTAGRAM_API_VERSION)

    def me(self):
        return self._request("GET", "me?fields=user_id,username")

    def send_text(self, to, text):
        return self._request(
            "POST", "me/messages", {"recipient": {"id": to}, "message": {"text": text}}
        )
