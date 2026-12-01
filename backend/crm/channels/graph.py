"""Клиент WhatsApp Business Cloud API (Meta Graph API).

Хост фиксирован, ключ доступа передаётся заголовком. Ошибки транспорта
заменяются собственным исключением без текста запроса и ключа.
"""

import http.client
import json
import ssl
from typing import Protocol

from django.conf import settings

HOST = "graph.facebook.com"


class GraphError(Exception):
    def __init__(self, status=0, code="network_error"):
        super().__init__(code)
        self.status, self.code = status, code


class GraphClient(Protocol):
    def send_text(self, phone_number_id: str, to: str, text: str) -> dict: ...


class GraphApiClient:
    def __init__(self, access_token: str, version: str | None = None):
        self._token = access_token
        self.version = version or settings.CRM_WHATSAPP_API_VERSION

    def _post(self, path, payload, timeout=20):
        connection = http.client.HTTPSConnection(
            HOST, timeout=timeout, context=ssl.create_default_context()
        )
        try:
            connection.request(
                "POST",
                f"/{self.version}/{path}",
                body=json.dumps(payload, ensure_ascii=False).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._token}",
                },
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

    def send_text(self, phone_number_id, to, text):
        return self._post(
            f"{phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "text",
                "text": {"preview_url": False, "body": text},
            },
        )
