from django.urls import path

from . import bridge, library, views

company = "organizations/<uuid:organization_id>"
lead = f"{company}/leads/<uuid:lead_id>/assistant"

urlpatterns = [
    path(f"{company}/assistant/library/preview/", library.preview),
    path(f"{company}/assistant/library/search/", library.search),
    path(f"{company}/assistant/library/save/", library.save),
    path("assistant/reports/webhook/", bridge.report),
    path(f"{company}/conversations/<uuid:chat_id>/draft/", views.draft),
    path(f"{company}/assistant/usage/", views.usage),
    path(f"{company}/assistant/summary/", views.summary),
    path(f"{company}/assistant/", views.assistant_settings),
    path(f"{lead}/<uuid:run_id>/apply/", views.apply_run),
    path(f"{lead}/", views.lead_runs),
    path(f"{lead}/analyze/", views.analyze_lead),
    path(f"{lead}/call/", views.analyze_call),
]
