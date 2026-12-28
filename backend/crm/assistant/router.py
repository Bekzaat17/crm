"""Выбор профиля до резервирования и повторное открытие закреплённого профиля."""

import hashlib
import json
import os
import re
from dataclasses import replace
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from crm.core.errors import ApiError

from .catalog import OPENAI
from .factory import AssistantConfig, kit_for
from .models import AssistantRun

SYSTEM = "system"
OFF = "off"
KINDS = dict(AssistantRun.Kind.choices)
KINDS.pop("translate")  # Отдельного вызова перевода в мосте сейчас нет.


def profiles():
    try:
        entries = json.loads(settings.AI_PROFILES)
        if (
            not isinstance(entries, dict)
            or len(entries) > 50
            or any(
                k in (SYSTEM, OFF) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", k)
                for k in entries
            )
        ):
            raise ValueError
        return entries
    except (ValueError, TypeError):
        raise ApiError("Проверьте каталог моделей на сервере.", 503)


def direct_openai(kit):
    return bool(
        kit
        and kit.name == "openai"
        and kit.config.api_key
        and (kit.config.base_url or os.getenv("OPENAI_BASE_URL", "")).rstrip("/")
        in ("", "https://api.openai.com/v1")
    )


def profile(name):
    if name == OFF:
        return None
    if "@" in name:
        base, version = name.split("@", 1)
        if version not in OPENAI:
            return None
        connection = profile(base)
        if not direct_openai(connection):
            return None
        kit = kit_for(replace(connection.config, model=OPENAI[version].snapshot))
        # Версии используют один счёт, общий бюджет и общую очередь подключения.
        kit.profile = base
        kit.route = name
        kit.managed = connection.managed
        return kit
    catalog = profiles()
    try:
        if name == SYSTEM:
            config = AssistantConfig.from_settings()
        else:
            item = catalog[name]
            if isinstance(item, dict) and "preset" in item:
                if set(item) - {"preset", "api_key_env"}:
                    raise ValueError
                item = dict(
                    provider="openai",
                    model=OPENAI[item["preset"]].snapshot,
                    api_key_env=item.get("api_key_env", "CRM_AI_OPENAI_KEY"),
                )
            if (
                not isinstance(item, dict)
                or not all(isinstance(v, str) for v in item.values())
                or not item.get("model")
            ):
                raise ValueError
            if set(item) - {
                "provider",
                "model",
                "transcribe_model",
                "base_url",
                "transcribe_url",
                "api_key_env",
                "transcribe_api_key_env",
            } or any(
                len(item.get(key, "")) > 120 for key in ("model", "transcribe_model")
            ):
                raise ValueError
            values = item.copy()
            for key in ("api_key", "transcribe_api_key"):
                if key in values:
                    raise ValueError
                ref = values.pop(key + "_env", None)
                if ref:
                    if not re.fullmatch("CRM_AI_[A-Z0-9_]+", ref) or not os.getenv(ref):
                        raise ValueError
                    values[key] = os.environ[ref]
            config = AssistantConfig(**values)
            for url in [config.base_url, config.transcribe_url]:
                if url:
                    parts = urlsplit(url)
                    if (
                        not parts.hostname
                        or parts.username
                        or parts.password
                        or parts.query
                        or parts.fragment
                        or (
                            parts.scheme != "https"
                            and not (
                                parts.scheme == "http"
                                and parts.hostname in ("localhost", "127.0.0.1", "::1")
                            )
                        )
                    ):
                        raise ValueError
            if config.provider == "anthropic" and config.base_url:
                raise ValueError
        kit = kit_for(config)
        if kit:
            kit.profile = name
            kit.managed = bool(catalog)
        return kit
    except (KeyError, ImproperlyConfigured, ValueError, TypeError):
        return None


def fingerprint(kit):
    cfg = kit.config
    public = [
        kit.name,
        cfg.model,
        cfg.base_url,
        cfg.transcribe_url,
        cfg.transcribe_model,
        kit.external,
        kit.managed,
        getattr(kit, "epoch", 0),
    ]
    return hashlib.sha256(json.dumps(public).encode()).hexdigest()


def target(routes, kind):
    if routes.get("stop"):
        return OFF
    return routes.get("overrides", {}).get(kind, routes.get("default", SYSTEM))


def resolve(account, kind):
    kit = profile(target(account.routing, kind))
    if kit:
        kit.epoch = account.routing.get("epochs", {}).get(kind, 0)
    return kit


def pinned(run, account):
    route = run.pricing.get("route", run.pricing.get("profile", SYSTEM))
    if target(account.routing, run.kind) != route:
        raise ApiError("Агент остановлен администратором.", 409)
    kit = profile(route)
    if kit:
        kit.epoch = account.routing.get("epochs", {}).get(run.kind, 0)
    if not kit or run.pricing.get("fingerprint") != fingerprint(kit):
        raise ApiError("Профиль ИИ изменён или отключён.", 409)
    return kit


def check_limits(account, kind, total, feature):
    limits = account.routing.get("limits", {})
    for key, amount in [("company", total), (kind, feature)]:
        if key in limits and (not limits[key] or amount > limits[key]):
            raise ApiError("Исчерпан лимит ИИ, установленный платформой.", 409)
