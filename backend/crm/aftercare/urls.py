from django.urls import path

from . import views

company = "organizations/<uuid:organization_id>"

urlpatterns = [
    path(f"{company}/aftercare/", views.aftercare),
    path(f"{company}/aftercare/<uuid:case_id>/close/", views.close),
    path(f"{company}/aftercare/checkins/<uuid:checkin_id>/", views.checkin),
    path(f"{company}/leads/<uuid:lead_id>/aftercare/", views.lead_aftercare),
    path(f"{company}/leads/<uuid:lead_id>/aftercare/discharge/", views.discharge),
    path(f"{company}/graduates/", views.graduates),
]
