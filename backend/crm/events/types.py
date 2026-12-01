from django.db import models


class EventType(models.TextChoices):
    """Типы событий. Значение хранится в БД: переименовывать нельзя."""

    LEAD_CREATED = "lead.created", "Обращение создано"
    LEAD_STAGE_CHANGED = "lead.stage_changed", "Этап обращения изменён"
    LEAD_ASSIGNED = "lead.assigned", "Сменился ответственный"
    LEAD_CONTACTED = "lead.contacted", "Отмечен итог звонка"
    MESSAGE_RECEIVED = "message.received", "Клиент написал в мессенджер"
