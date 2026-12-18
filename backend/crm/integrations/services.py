import uuid

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.dateparse import parse_date

from crm.core.crypto import decrypt, encrypt
from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.core.validation import clean_text, identifier, optional, require_version
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.models import Client, LeadActivity
from crm.sales.selectors import find_lead

from .address import normalize_domain
from .models import AdmissionTransfer, RehubCenter
from .selectors import find_center
from .transport import HTTPSClient, Transport


@transaction.atomic
def create_center(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_CENTERS)
    center = RehubCenter.objects.create(
        organization_id=company_id,
        name=clean_text(data.get("name"), "Название центра", 160),
        domain=normalize_domain(data.get("address")),
    )
    audit.record(company_id, actor, "center.created", center.id)
    return center


@transaction.atomic
def update_center(actor, company_id, center_id, data):
    get_membership(actor, company_id, Perm.MANAGE_CENTERS)
    center = find_center(company_id, center_id, lock=True)
    require_version(center, data, "Центр изменился. Обновите список.")
    if "address" in data and normalize_domain(data["address"]) != center.domain:
        if center.admissiontransfer_set.exists():
            raise ApiError(
                "У центра уже есть передачи. Для другого домена создайте новый центр.",
                409,
            )
        center.domain = normalize_domain(data["address"])
        center.encrypted_key = ""
        center.verified_at = None
        center.dependency_catalog = None
    if "name" in data:
        center.name = clean_text(data["name"], "Название центра", 160)
    if "key" in data:
        key = clean_text(data["key"], "Ключ подключения", 256)
        if any(c.isspace() for c in key):
            raise ApiError("Ключ не должен содержать пробелы.")
        center.encrypted_key = encrypt(key)
        center.verified_at = None
        center.dependency_catalog = None
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ApiError("Некорректное состояние центра.")
        center.is_active = data["is_active"]
    center.version += 1
    center.save()
    audit.record(company_id, actor, "center.updated", center.id)
    return center


def verify_center(actor, company_id, center_id, transport: Transport | None = None):
    get_membership(actor, company_id, Perm.MANAGE_CENTERS)
    center = find_center(company_id, center_id)
    if not center.is_active or not center.encrypted_key:
        raise ApiError("Сначала сохраните ключ активного центра.")
    try:
        reply = (transport or HTTPSClient()).request(
            center.domain, decrypt(center.encrypted_key), "/crm/health"
        )
    except (OSError, ValueError):
        raise ApiError("Не удалось установить безопасное соединение с центром.", 502)
    if (
        reply.status != 200
        or reply.data.get("schema_version") != 1
        or reply.data.get("company_id") != str(company_id)
        or reply.data.get("connection_id") != str(center.id)
    ):
        raise ApiError(
            "Центр не подтвердил подключение. Проверьте ключ, API и сетевой доступ.",
            400,
        )
    catalog = reply.data.get("dependency_types")
    if reply.data.get("admission_version") != 2 or not isinstance(catalog, list):
        raise ApiError(
            "Обновите интеграцию RehubPro в центре для создания обеих карточек."
        )
    catalog = [
        {
            "code": clean_text(row.get("code"), "Код", 10),
            "name": clean_text(row.get("name"), "Зависимость", 255),
        }
        for row in catalog
        if isinstance(row, dict)
    ]
    if len({item["code"] for item in catalog}) != len(reply.data["dependency_types"]):
        raise ApiError("Ошибка справочника зависимостей центра.")
    updated = RehubCenter.objects.filter(
        pk=center.id, version=center.version, is_active=True
    ).update(
        verified_at=timezone.now(), dependency_catalog=catalog, version=F("version") + 1
    )
    if not updated:
        raise ApiError(
            "Подключение изменилось во время проверки. Повторите проверку.", 409
        )
    center.refresh_from_db()
    return center


def admission_payload(lead, center, operation_id, data):
    birthday = lead.client.date_of_birth
    try:
        admission = parse_date(data.get("date_of_admission", ""))
    except (ValueError, TypeError):
        admission = None
    if not admission or admission > timezone.localdate():
        raise ApiError(
            "Подтвердите фактическую дату поступления, не позднее сегодняшней."
        )
    if data.get("confirmed") is not True:
        raise ApiError("Необходимо подтвердить данные и передачу клиента.")
    person = {
        field: clean_text(data.get(field), label, 100)
        for field, label in [("last_name", "Фамилия"), ("first_name", "Имя")]
    }
    middle = data.get("middle_name", "")
    if not isinstance(middle, str) or len(middle) > 100:
        raise ApiError("Некорректное отчество.")
    person.update(
        {
            "middle_name": middle.strip(),
            "date_of_birth": birthday.isoformat() if birthday else None,
        }
    )
    if birthday and birthday > admission:
        raise ApiError("Дата рождения позже поступления.")
    codes = data.get("dependency_codes")
    available = {entry["code"] for entry in center.dependency_catalog}
    if (
        not isinstance(codes, list)
        or len(codes) > 20
        or not all(isinstance(c, str) and c in available for c in codes)
        or len(set(codes)) != len(codes)
    ):
        raise ApiError("Выберите виды зависимости из справочника центра.")
    if not codes and data.get("clarify") is not True:
        raise ApiError("Выберите зависимость или отметьте, что её нужно уточнить.")
    return {
        "schema_version": 2,
        "company_id": str(center.organization_id),
        "connection_id": str(center.id),
        "external_admission_id": str(operation_id),
        "external_client_id": str(lead.client_id),
        "person": person,
        "admission": {
            "date_of_admission": admission.isoformat(),
            "dependency_codes": sorted(codes),
            "resident_note": optional(
                data, "resident_note", 16000, "Заметка резидента"
            ),
            "family_note": optional(data, "family_note", 5000, "Примечание СОЗА"),
        },
        "contact": {"city": lead.client.city if len(lead.client.city) <= 100 else ""},
        "relatives": family_contacts(lead),
    }


def family_contacts(lead):
    """В СОЗА есть три пары имени и телефона. Первым идёт обратившийся."""
    contacts = list(lead.client.contacts.order_by("id"))
    contacts.sort(key=lambda c: c.pk != lead.caller_id)
    result = []
    for contact in contacts[:3]:
        number = phone_digits(contact.phone)
        phone = number if len(number) == 11 and number.startswith("7") else ""
        result.append({"name": contact.name, "phone": phone})
    return result


def draft(lead):
    entered = lead.stage_changes.filter(to_stage=lead.stage).order_by("-at").first()
    return dict(
        date=timezone.localdate(entered.at if entered else None).isoformat(),
        resident_note=lead.client.notes,
        family_note="",
        city=lead.client.city if len(lead.client.city) <= 100 else "",
        relatives=family_contacts(lead),
        client_version=lead.client.version,
    )


@transaction.atomic
def queue_admission(actor, company_id, lead_id, data):
    member = get_membership(actor, company_id, Perm.SEND_ADMISSIONS)
    lead = find_lead(member, lead_id, lock=True)
    center = find_center(company_id, identifier(data.get("center_id")), lock=True)
    if not center.is_active or not center.verified_at:
        raise ApiError("Выберите проверенный активный центр.")
    if lead.stage.kind != "admitted":
        raise ApiError("Сначала отметьте фактическое поступление.", 409)
    if center.dependency_catalog is None or center.version != data.get(
        "center_version"
    ):
        raise ApiError("Подключение изменилось. Проверьте центр и обновите форму.", 409)
    lead.client = Client.objects.select_for_update().get(
        pk=lead.client_id, organization_id=company_id
    )
    if lead.version != data.get("version"):
        raise ApiError("Обращение изменилось. Откройте его заново.", 409)
    if data.get("client_version") != lead.client.version:
        raise ApiError(
            "Карточка клиента изменилась. Обновите предпросмотр передачи.", 409
        )
    operation_id = uuid.uuid4()
    active = (
        AdmissionTransfer.objects.select_for_update()
        .filter(lead=lead)
        .exclude(status="replaced")
    )
    if data.get("replace_id"):
        previous = active.filter(pk=identifier(data["replace_id"])).first()
        if (
            not previous
            or not previous.can_replace
            or (previous.status == "conflict" and previous.center_id != center.id)
        ):
            raise ApiError("Передачу нельзя заменить. Обновите историю.", 409)
        previous.status = "replaced"
        previous.save(update_fields=["status"])
    if active.exclude(center=center).exists():
        raise ApiError("Поступление уже подтверждено для другого центра.", 409)
    payload = admission_payload(lead, center, operation_id, data)
    existing = active.filter(center=center).first()
    if existing:
        if {
            k: v for k, v in existing.payload.items() if k != "external_admission_id"
        } != {k: v for k, v in payload.items() if k != "external_admission_id"}:
            raise ApiError(
                "Для этого обращения уже зафиксирована другая передача. Проверьте её историю.",
                409,
            )
        return existing, False
    transfer = AdmissionTransfer.objects.create(
        id=operation_id, lead=lead, center=center, payload=payload, confirmed_by=actor
    )
    LeadActivity.objects.create(
        lead=lead,
        actor=actor,
        kind="transfer",
        text=f"Подтверждена передача в центр «{center.name}»",
    )
    return transfer, True


@transaction.atomic
def retry_admission(actor, company_id, transfer_id):
    member = get_membership(actor, company_id, Perm.SEND_ADMISSIONS)
    lead_id = (
        AdmissionTransfer.objects.filter(
            pk=transfer_id, lead__organization_id=company_id
        )
        .values_list("lead_id", flat=True)
        .first()
    )
    if not lead_id:
        raise ApiError("Передача не найдена.", 404)
    if find_lead(member, lead_id, lock=True).stage.kind != "admitted":
        raise ApiError("Повтор возможен только после поступления.", 409)
    transfer = (
        AdmissionTransfer.objects.select_for_update()
        .filter(pk=transfer_id, lead__organization_id=company_id)
        .first()
    )
    if not transfer:
        raise ApiError("Передача не найдена.", 404)
    if transfer.status in ("cancelled", "replaced") or transfer.can_replace:
        raise ApiError("Подтвердите новую передачу.", 409)
    if transfer.status in ("delivered", "sending", "pending", "retry"):
        raise ApiError("Передача уже доставлена или находится в очереди.", 409)
    if not transfer.center.is_active or not transfer.center.verified_at:
        raise ApiError("Сначала восстановите проверенное подключение.")
    transfer.status = "pending"
    transfer.cycle_attempts = 0
    transfer.next_attempt_at = timezone.now()
    transfer.lease_until = None
    transfer.lease_id = None
    transfer.save()
    audit.record(company_id, actor, "transfer.retried", transfer.id)
    return transfer
