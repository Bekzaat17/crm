from django.urls import path

from . import views

company = "organizations/<uuid:organization_id>"

urlpatterns = [
    path(f"{company}/scenarios/", views.scenarios),
    path(f"{company}/scenarios/<uuid:scenario_id>/", views.edit_scenario),
    path(f"{company}/scenarios/<uuid:scenario_id>/delete/", views.delete_scenario),
    path(f"{company}/leads/<uuid:lead_id>/scenario-runs/", views.lead_runs),
]
