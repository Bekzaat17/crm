"""WAHA Core. Каждый адрес обслуживает одну отдельную сессию default."""

import base64
import json
import re
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import requests
from django.conf import settings
from urllib3.exceptions import HTTPError

from crm.core.errors import ApiError

SESSION = "/api/sessions/default"
OFFLINE = "Сервер WhatsApp недоступен. Проверьте подключение и повторите попытку."


@dataclass(frozen=True)
class Node:
    url: str
    key: str
    organization: str = ""


def nodes():
    try:
        raw = json.loads(settings.WAHA_NODES)
        result = {}
        for name, item in raw.items():
            url = item["url"].rstrip("/")
            parsed = urlsplit(url)
            if (
                not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", name)
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.scheme not in ("http", "https")
                or not isinstance(item["key"], str)
                or len(item["key"]) < 16
                or any(n.url == url or n.key == item["key"] for n in result.values())
            ):
                raise ValueError
            if not item.get("organization") and parsed.hostname not in (
                "localhost",
                "127.0.0.1",
                "::1",
            ):
                raise ValueError
            result[name] = Node(url, item["key"], item.get("organization", ""))
        return result
    except (AttributeError, ValueError, TypeError, KeyError):
        raise ApiError("Проверьте настройки серверов WhatsApp.", 503) from None


def identity(me):
    if isinstance(me, dict):
        match = re.fullmatch(
            r"([0-9]{6,15})(?::[0-9]+)?@(?:c\.us|s\.whatsapp\.net)", str(me.get("id"))
        )
        if match:
            return match[1]
    return ""


class Client:
    def __init__(self, account):
        self.node = nodes().get(account.waha_slot)
        if not self.node or self.node.organization not in (
            "",
            str(account.organization_id),
        ):
            raise ApiError("Сервер номера не настроен.", 503)
        self.tag = str(account.pk)

    def request(
        self, method, path, data=None, *, png=False, missing=False, collection=False
    ):
        headers = {
            "X-Api-Key": self.node.key,
            "Accept": "image/png" if png else "application/json",
        }
        try:
            with requests.request(
                method,
                self.node.url + path,
                headers=headers,
                json=data,
                timeout=(3, 8),
                allow_redirects=False,
                stream=True,
            ) as response:
                if missing and response.status_code == 404:
                    return None
                if not 200 <= response.status_code < 300:
                    raise ApiError(OFFLINE, 502)
                limit = 4194304 if collection else 524288
                body = response.raw.read(limit + 1, decode_content=True)
                if len(body) > limit:
                    raise ValueError
                if png:
                    if not body.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError
                    return "data:image/png;base64," + base64.b64encode(body).decode()
                if method == "DELETE" or not body:
                    return {}
                result = json.loads(body)
                if not isinstance(result, list if collection else dict):
                    raise ValueError
                return result
        except (requests.RequestException, HTTPError, ValueError, OSError) as exc:
            raise ApiError(OFFLINE, 502) from exc

    def session(self):
        current = self.request("GET", SESSION, missing=True)
        if current is not None:
            metadata = (current.get("config") or {}).get("metadata") or {}
            if metadata.get("crm") != self.tag:
                raise ApiError(
                    "Сервер уже занят другой сессией. Обратитесь к администратору.", 409
                )
        return current

    def start(self, url, secret):
        current = self.session()
        if current is None:
            hook = {
                "url": url,
                "events": ["message.any", "session.status"],
                "hmac": {"key": secret},
                "retries": {"policy": "exponential", "delaySeconds": 2, "attempts": 5},
            }
            self.request(
                "POST",
                "/api/sessions",
                {
                    "name": "default",
                    "start": True,
                    "config": {
                        "metadata": {"crm": self.tag},
                        "noweb": {"store": {"enabled": True, "fullSync": False}},
                        "webhooks": [hook],
                    },
                },
            )
        elif current.get("status") in ("STOPPED", "FAILED"):
            action = "start" if current["status"] == "STOPPED" else "restart"
            self.request("POST", SESSION + "/" + action, {})

    def history(self, start, end, offset, limit):
        query = urlencode(
            {
                "filter.timestamp.gte": start,
                "filter.timestamp.lte": end,
                "downloadMedia": "false",
                "offset": offset,
                "limit": limit,
            }
        )
        rows = self.request(
            "GET", "/api/default/chats/all/messages?" + query, collection=True
        )
        if not isinstance(rows, list) or len(rows) > limit:
            raise ApiError("Не удалось проверить историю WhatsApp.", 502)
        return rows

    def remove(self):
        if self.session() is not None:
            self.request("DELETE", SESSION)

    def qr(self):
        return self.request("GET", "/api/default/auth/qr", png=True)

    def send(self, number, chat, text):
        current = self.session()
        if (
            not current
            or current.get("status") != "WORKING"
            or identity(current.get("me")) != number
        ):
            raise ApiError("Нет соединения с подключённым номером.", 409)
        return self.request(
            "POST",
            "/api/sendText",
            {"session": "default", "chatId": chat, "text": text},
        )
