"""Черновики библиотеки центра. Импорт и поиск не создают заданий генерации."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore

from django.http import JsonResponse

from crm.core.errors import ApiError
from crm.core.http import endpoint, parse_json_object
from crm.core.throttle import throttle
from crm.core.validation import clean_text
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.services import company_branch

from . import knowledge, services

_slots = BoundedSemaphore(2)


def file_for(request, org, limit):
    get_membership(request.user, org, Perm.MANAGE_AI)
    files = request.FILES.getlist("file")
    if len(files) != 1 or len(request.FILES) != 1 or not files[0].size:
        raise ApiError("Выберите один непустой файл.")
    if files[0].size > limit:
        raise ApiError("Файл превышает допустимый размер.", 413)
    return files[0]


def branch_for(org, value):
    return str(company_branch(org, value).pk) if value else ""


@endpoint(["POST"], authenticated=True, multipart=True)
def preview(request, organization_id):
    file = file_for(request, organization_id, 5 * 1024**2)
    if Path(file.name).suffix.lower() not in {".pdf", ".docx", ".csv", ".xlsx"}:
        raise ApiError("Поддерживаются PDF, DOCX, XLSX и CSV.", 415)
    branch = branch_for(organization_id, request.payload.get("branch_id"))
    throttle("rag-import", organization_id, 30)
    if not _slots.acquire(blocking=False):
        raise ApiError("Импорт занят. Попробуйте чуть позже.", 429)
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                str(Path(__file__).with_name("document_reader.py")),
                file.name,
            ],
            input=file.read(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PYTHONUTF8": "1"},
            timeout=10,
            check=True,
        )
        result = json.loads(proc.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        raise ApiError(
            "Документ слишком сложный или повреждён. Разделите его на части."
        )
    finally:
        _slots.release()
    if "error" in result:
        raise ApiError(result["error"])
    rows = knowledge.validate(
        organization_id,
        [
            dict(
                row,
                branch_id=branch,
                origin=hashlib.sha256(file.name.casefold().encode()).hexdigest(),
            )
            for row in result["items"]
        ],
    )
    return JsonResponse({"items": rows}, headers={"Cache-Control": "no-store"})


def payload(request, org):
    # Большие наборы отправляем отдельной частью формы, сохраняя общий лимит JSON API.
    return parse_json_object(file_for(request, org, 512 * 1024).read())


@endpoint(["POST"], authenticated=True, multipart=True)
def save(request, organization_id):
    data = payload(request, organization_id)
    cfg = services.update_settings(request.user, organization_id, data)
    return JsonResponse({"version": cfg.version})


@endpoint(["POST"], authenticated=True, multipart=True)
def search(request, organization_id):
    data = payload(request, organization_id)
    throttle("rag-search", organization_id, 12, 60)
    if data.get("semantic") is True:
        throttle("rag-preview", "platform", 120, 60)
    branch = branch_for(organization_id, data.get("branch_id"))
    query = clean_text(data.get("query"), "Вопрос", 500)
    rows = knowledge.validate(organization_id, data.get("knowledge"))
    items, mode = knowledge.retrieve(
        organization_id, branch, rows, query, data.get("semantic") is True
    )
    return JsonResponse(
        {"items": items, "semantic": mode}, headers={"Cache-Control": "no-store"}
    )
