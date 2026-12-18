from django.urls import path

from . import views

company = "organizations/<uuid:organization_id>"

urlpatterns = [
    path(f"{company}/inbox/<uuid:lead_id>/repeat/", views.repeat_inquiry),
    path(f"{company}/inbox/", views.inbox),
    path(f"{company}/inquiries/", views.take_inquiry),
    path(f"{company}/inquiries/lookup/", views.lookup),
    path(f"{company}/distribution/", views.distribution_rule),
    path(f"{company}/web-forms/", views.web_forms),
    path(f"{company}/web-forms/<uuid:form_id>/", views.edit_web_form),
    path(f"{company}/web-forms/<uuid:form_id>/rotate/", views.rotate_web_form_key),
    path("public/forms/<str:public_key>/", views.submit_web_form),
]
