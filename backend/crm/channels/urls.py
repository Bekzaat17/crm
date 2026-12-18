from django.urls import path

from . import views

company = "organizations/<uuid:organization_id>"

urlpatterns = [
    path(f"{company}/channels/", views.channels),
    path(f"{company}/channels/waha/", views.start_waha),
    path(f"{company}/channels/<uuid:account_id>/waha/", views.waha_session),
    path(f"{company}/channels/<uuid:account_id>/", views.edit_channel),
    path(
        f"{company}/conversations/<uuid:conversation_id>/reply/",
        views.reply,
    ),
    path("channels/<uuid:account_id>/webhook/", views.webhook),
]
