from django.urls import path

from . import routing, views

urlpatterns = [
    path("platform/companies/<uuid:organization_id>/rename/", views.rename),
    path("platform/companies/<uuid:organization_id>/delete/", views.delete),
    path("platform/companies/<uuid:organization_id>/ai-router/", routing.routes),
    path("platform/companies/", views.companies),
    path(
        "platform/companies/<uuid:organization_id>/owner-invitation/",
        views.reinvite_owner,
    ),
]
