from importlib import import_module

from django.apps import AppConfig

# Модули с подписчиками доменных событий: регистрируются при запуске.
EVENT_SUBSCRIBERS = (
    "crm.notifications.subscribers",
    "crm.automation.engine",
)


class CrmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "crm"
    verbose_name = "RehubPro CRM"

    def ready(self):
        for module in EVENT_SUBSCRIBERS:
            import_module(module)
