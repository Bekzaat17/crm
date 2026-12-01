from django.urls import path

from . import views

company = "organizations/<uuid:organization_id>"
lead = f"{company}/leads/<uuid:lead_id>/assistant"

urlpatterns = [
    path(f"{company}/assistant/", views.assistant_settings),
    path(f"{lead}/", views.lead_runs),
    path(f"{lead}/analyze/", views.analyze_lead),
    path(f"{lead}/call/", views.analyze_call),
]
