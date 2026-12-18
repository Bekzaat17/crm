from functools import wraps

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from crm.conversations.serializers import message_data
from crm.core.errors import ApiError
from crm.core.http import endpoint
from crm.core.throttle import throttle
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm

from . import pairing, services
from .serializers import channel_data

MAX_WEBHOOK_BODY = 1024 * 1024

# --- Кабинет CRM (сессия и CSRF) ---


@endpoint(["GET", "POST"], authenticated=True)
def channels(request, organization_id):
    if request.method == "POST":
        account, verify_token = services.connect_channel(
            request.user, organization_id, request.payload
        )
        data = channel_data(account)
        # Токен проверки вебхука нужен для кабинета Meta — показывается один раз.
        if verify_token:
            data["verify_token"] = verify_token
        return JsonResponse(data, status=201)
    get_membership(request.user, organization_id, Perm.MANAGE_INTAKE)
    return JsonResponse(
        {
            "items": [
                channel_data(a)
                for a in services.company_channels(organization_id)
                if a.provider != "waha" or a.waha_slot
            ]
        }
    )


@endpoint(["POST"], authenticated=True)
def start_waha(request, organization_id):
    account = pairing.reserve(request.user, organization_id, request.payload)
    return JsonResponse({"id": str(account.pk)}, status=201)


@endpoint(["POST"], authenticated=True)
def waha_session(request, organization_id, account_id):
    account = pairing.account_for(request.user, organization_id, account_id)
    action = request.payload.get("action")
    if action == "auto":
        from .greeting import toggle

        return JsonResponse(
            {
                "auto_reply": toggle(
                    account, request.user, request.payload.get("enabled")
                )
            }
        )
    if action == "disconnect":
        pairing.disconnect(request.user, account)
        return JsonResponse({"state": "CLOSED"})
    if action not in ("start", "status"):
        raise ApiError("Выберите действие.")
    response = JsonResponse(pairing.session(account, action))
    response["Cache-Control"] = "private, no-store"
    return response


@endpoint(["POST"], authenticated=True)
def edit_channel(request, organization_id, account_id):
    account = services.update_channel(
        request.user, organization_id, account_id, request.payload
    )
    return JsonResponse(channel_data(account))


@endpoint(["POST"], authenticated=True)
def reply(request, organization_id, conversation_id):
    message = services.reply(
        request.user, organization_id, conversation_id, request.payload
    )
    return JsonResponse(message_data(message), status=201)


# --- Вебхуки провайдеров (без cookie: подпись провайдера) ---


def webhook_endpoint(view):
    @csrf_exempt
    @wraps(view)
    def wrapped(request, account_id):
        try:
            account = services.active_account(account_id)
            if account.provider != "waha":
                throttle("channel-webhook", str(account_id), 3000, 3600)
            return view(request, account)
        except ApiError as exc:
            return JsonResponse({"error": exc.message}, status=exc.status)

    return wrapped


@webhook_endpoint
def webhook(request, account):
    if request.method == "GET":
        challenge = services.verify_subscription(account, request.GET)
        return HttpResponse(challenge, content_type="text/plain")
    if request.method != "POST":
        return JsonResponse({"error": "Метод не поддерживается."}, status=405)
    body = request.read(MAX_WEBHOOK_BODY + 1)
    if len(body) > MAX_WEBHOOK_BODY:
        return JsonResponse({"error": "Слишком большой запрос."}, status=413)
    if account.provider == "waha":
        from .providers import kit_for

        if not kit_for(account).verify(request.headers, body):
            raise ApiError("Некорректная подпись.", 403)
        throttle("channel-webhook", str(account.pk), 3000, 3600)
    accepted = services.receive_webhook(account, request.headers, body)
    return JsonResponse({"accepted": accepted})
