"""HTTP-обёртка публичных форм сайта.

Сессия и cookie не используются: форма отправляется с чужого сайта, а
доступ определяет только ключ формы. Поэтому CSRF здесь не применяется,
ответ разрешён любому источнику (CORS без учётных данных). Принимаются JSON и
обычная отправка формы (`application/x-www-form-urlencoded`) — так шлют
конструкторы сайтов.
"""

from functools import wraps
from urllib.parse import parse_qsl

from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from crm.core.errors import ApiError
from crm.core.http import parse_json_object
from crm.core.throttle import client_ip, throttle

MAX_BODY = 16 * 1024
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
}


def _payload(request):
    raw = request.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise ApiError("Слишком большая заявка.", 413)
    if request.content_type == "application/json":
        return parse_json_object(raw)
    if request.content_type == "application/x-www-form-urlencoded":
        try:
            return dict(parse_qsl(raw.decode(), keep_blank_values=True))
        except UnicodeDecodeError:
            raise ApiError("Некорректная кодировка заявки.")
    raise ApiError("Отправьте заявку в формате JSON или формы.", 415)


def _with_cors(response):
    for header, value in CORS.items():
        response[header] = value
    return response


def public_form_endpoint(view):
    @csrf_exempt
    @wraps(view)
    def wrapped(request, public_key):
        if request.method == "OPTIONS":
            return _with_cors(HttpResponse(status=204))
        if request.method != "POST":
            return _with_cors(
                JsonResponse({"error": "Метод не поддерживается."}, status=405)
            )
        try:
            throttle("web-form-ip", client_ip(request), 10, 900)
            throttle("web-form", public_key[:64], 300, 3600)
            request.payload = _payload(request)
            return _with_cors(view(request, public_key))
        except ApiError as exc:
            return _with_cors(JsonResponse({"error": exc.message}, status=exc.status))
        except IntegrityError:
            return _with_cors(
                JsonResponse({"error": "Повторите отправку."}, status=409)
            )

    return wrapped
