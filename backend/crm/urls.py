from django.urls import include, path

# Маршруты доменов; URL API не зависят от порядка: path() сопоставляет путь целиком.
urlpatterns = [
    path("", include("crm.integrations.urls")),
    path("", include("crm.work.urls")),
    path("", include("crm.analytics.urls")),
    path("", include("crm.sales.urls")),
    path("", include("crm.intake.urls")),
    path("", include("crm.assistant.urls")),
    path("", include("crm.automation.urls")),
    path("", include("crm.channels.urls")),
    path("", include("crm.aftercare.urls")),
    path("", include("crm.accounts.urls")),
    path("", include("crm.organizations.urls")),
    path("", include("crm.notifications.urls")),
    path("", include("crm.conversations.urls")),
    path("", include("crm.platform_admin.urls")),
]
