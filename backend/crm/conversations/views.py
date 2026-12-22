from django.http import JsonResponse

from crm.core.http import endpoint
from crm.core.throttle import throttle
from crm.organizations.context import get_membership

from . import tokens, tracking, workspace
from .http import extension_endpoint
from .selectors import lead_conversations, lead_search, ordered_messages
from .serializers import conversation_data, lead_option, token_data
from .services import import_fragment

# --- Кабинет CRM (сессия и CSRF) ---


@endpoint(["GET", "POST"], authenticated=True)
def extension_tokens(request, organization_id):
    member = get_membership(request.user, organization_id)
    if request.method == "POST":
        token, secret = tokens.issue_token(
            request.user, organization_id, request.payload
        )
        return JsonResponse(token_data(token, secret), status=201)
    return JsonResponse(
        {"items": [token_data(t) for t in tokens.visible_tokens(member)[:50]]}
    )


@endpoint(["POST"], authenticated=True)
def authorize_extension(request):
    throttle("extension-authorize", str(request.user.pk), 20)
    return JsonResponse(
        {"redirect": tokens.authorize_extension(request.user, request.payload)}
    )


@endpoint(["POST"], authenticated=True)
def revoke_extension_token(request, organization_id, token_id):
    token = tokens.revoke_token(request.user, organization_id, token_id)
    return JsonResponse(token_data(token))


@endpoint(["GET"], authenticated=True)
def conversations(request, organization_id, lead_id):
    member = get_membership(request.user, organization_id)
    conversations = lead_conversations(member, lead_id)
    if request.GET.get("before"):
        from django.db.models import Q

        from crm.core.errors import ApiError
        from crm.core.validation import identifier

        from .models import Message
        from .serializers import message_data

        cursor = (
            Message.objects.filter(
                conversation__in=conversations.values("pk"),
                pk=identifier(request.GET["before"]),
            )
            .select_related("batch", "conversation__account")
            .first()
        )
        if not cursor:
            raise ApiError("Сообщение недоступно.", 404)
        rows = Message.objects.filter(
            conversation_id=cursor.conversation_id
        ).select_related("delivery")
        if cursor.batch_id:
            rows = rows.filter(
                Q(batch__created_at__lt=cursor.batch.created_at)
                | Q(batch=cursor.batch, position__lt=cursor.position)
            )
        else:
            before = Q(created_at__lt=cursor.created_at) | Q(
                created_at=cursor.created_at, pk__lt=cursor.pk
            )
            if (
                cursor.conversation.account_id
                and cursor.conversation.account.provider == "waha"
            ):
                from django.db.models.functions import Coalesce

                rows = rows.annotate(actual_time=Coalesce("sent_at", "created_at"))
                stamp = cursor.sent_at or cursor.created_at
                before = Q(actual_time__lt=stamp) | (Q(actual_time=stamp) & before)
            rows = rows.filter(before)
        older = list(ordered_messages(rows)[:200])
        return JsonResponse({"items": [message_data(m) for m in reversed(older)]})
    return JsonResponse({"items": [conversation_data(c) for c in conversations]})


# --- API расширения (только Bearer-ключ) ---


@extension_endpoint(["GET"])
def ext_session(request):
    context = request.extension
    return JsonResponse(
        {
            "company": context.member.organization.name,
            "workspace": workspace.options(context.member)
            if context.token.workspace
            else None,
            "user": context.member.user.name,
            "expires_at": context.token.expires_at.isoformat(),
        }
    )


@extension_endpoint(["GET", "POST"])
def ext_leads(request):
    query = str(request.payload.get("q", request.GET.get("q", ""))).strip()[:160]
    return JsonResponse(
        {
            "items": [
                lead_option(lead)
                for lead in lead_search(request.extension.member, query)
            ]
        }
    )


@extension_endpoint(["POST"])
def ext_import(request):
    result, created = import_fragment(request.extension, request.payload)
    return JsonResponse(result, status=201 if created else 200)


@extension_endpoint(["POST"])
def ext_lookup(request):
    # POST: идентификатор чата (номер WhatsApp) не попадает в журналы адресов.
    return JsonResponse(tracking.lookup(request.extension.member, request.payload))


@extension_endpoint(["POST"])
def ext_revoke(request):
    """Выход из расширения отзывает его ключ."""
    tokens.revoke_current(request.extension.token)
    return JsonResponse({"revoked": True})


@extension_endpoint(["POST"])
def ext_track(request):
    return JsonResponse(tracking.track(request.extension, request.payload))


@extension_endpoint(["POST"])
def ext_untrack(request):
    return JsonResponse(tracking.untrack(request.extension, request.payload))


@extension_endpoint(["POST"])
def ext_create_lead(request):
    return JsonResponse(
        tracking.create_lead(request.extension, request.payload), status=201
    )


@extension_endpoint(["GET", "POST"])
def ext_match(request):
    leads = tracking.match_leads(
        request.extension.member, request.payload.get("phone", request.GET.get("phone"))
    )
    return JsonResponse({"items": [lead_option(lead) for lead in leads]})


@extension_endpoint(["POST"])
def ext_workspace(request):
    return JsonResponse(workspace.workspace(request.extension, request.payload))
