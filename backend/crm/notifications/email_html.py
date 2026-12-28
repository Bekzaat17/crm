"""HTML-версия письма создаётся только при отправке, после расшифровки."""

from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.template import Context, Engine

ACTIONS = {
    "invite": ("Приглашение в команду", "Принять приглашение"),
    "reset": ("Восстановление доступа", "Задать новый пароль"),
}


@lru_cache(maxsize=1)
def template():
    return Engine(dirs=[str(Path(__file__).parent / "templates")]).get_template(
        "message.html"
    )


def render_email(kind, content):
    title, action = ACTIONS.get(kind, ("Уведомление", "Открыть CRM"))
    body = content.body
    url = content.absolute_url
    if kind in ACTIONS:
        # Имя компании может содержать переносы. Используем только последнюю
        # служебную ссылку, сформированную LinkEmail, без разбора её параметров.
        parts = body.rsplit("\n\n", 2)
        if len(parts) != 3 or not parts[1].startswith(
            f"{settings.FRONTEND_URL}/{kind}#"
        ):
            return None
        body, url, _ = parts
    return template().render(
        Context(
            dict(
                title=title,
                body=body,
                action=action,
                url=url,
                logo=f"{settings.FRONTEND_URL}/logo.png",
                private_link=kind in ACTIONS,
            ),
            autoescape=True,
        )
    )
