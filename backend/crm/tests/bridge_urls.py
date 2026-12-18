from django.urls import include, path

urlpatterns = [
    path("api/", include("crm.urls")),
    path("crm/", include("crm_bridge.urls")),
]

# В полном приложении модель загружается через маршруты СОЗА.
# Здесь она также нужна Django для очистки связей тестовой БД.
from soza.models.soza_report import SozaReport  # noqa: E402,F401
