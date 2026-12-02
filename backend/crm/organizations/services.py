"""Компания, приглашения и состав команды. Не зависят от HTTP."""

from datetime import timedelta

from django.db import models, transaction
from django.utils import timezone

from crm.accounts.models import User
from crm.accounts.passwords import check_password
from crm.core.errors import ApiError
from crm.core.mail import Mailer, default_mailer
from crm.core.tokens import digest, new_token
from crm.core.validation import clean_email, clean_text, identifier

from . import audit
from .branches import find_branch
from .context import get_membership
from .emails import invitation_email
from .models import Branch, Invitation, Membership, Organization
from .permissions import Perm, require_manages

INVITABLE_ROLES = (
    Membership.Role.ADMIN,
    Membership.Role.LEAD,
    Membership.Role.MANAGER,
)


def create_organization(actor, name, owner=None):
    """Компания с основным филиалом; владелец — сразу или по приглашению."""
    organization = Organization.objects.create(name=name)
    if owner is not None:
        Membership.objects.create(
            user=owner, organization=organization, role=Membership.Role.OWNER
        )
    Branch.objects.create(organization=organization, name="Основной центр")
    audit.record(organization.id, actor, "organization.created", organization.id)
    return organization


def has_owner(organization_id):
    return Membership.objects.filter(
        organization_id=organization_id, role=Membership.Role.OWNER, is_active=True
    ).exists()


def invite_owner(actor, organization, email, mailer: Mailer | None = None):
    """Приглашение владельца новой компании. Вызывается сервисом платформы."""
    if has_owner(organization.id):
        raise ApiError("У компании уже есть владелец.", 409)
    now = timezone.now()
    # Действует только последнее приглашение владельца, на любой адрес.
    Invitation.objects.filter(
        organization=organization,
        accepted_at__isnull=True,
        revoked_at__isnull=True,
    ).filter(models.Q(role=Membership.Role.OWNER) | models.Q(email=email)).update(
        revoked_at=now
    )
    token = new_token()
    invitation = Invitation.objects.create(
        organization=organization,
        email=email,
        role=Membership.Role.OWNER,
        invited_by=actor,
        token_hash=digest(token),
        expires_at=now + timedelta(days=7),
    )
    audit.record(organization.id, actor, "invitation.created", invitation.id)
    (mailer or default_mailer()).send(invitation_email(invitation, token))
    return invitation


@transaction.atomic
def invite_member(actor, organization_id, data, mailer: Mailer | None = None):
    # Блокировка компании сериализует приглашения и изменения состава.
    membership = get_membership(actor, organization_id, Perm.MANAGE_TEAM, lock=True)
    organization = membership.organization
    email = clean_email(data.get("email"))
    role = data.get("role")
    if role not in INVITABLE_ROLES:
        raise ApiError("Выберите роль администратора, руководителя или менеджера.")
    require_manages(
        membership, role, "Администратора может пригласить только владелец."
    )
    if Membership.objects.filter(
        organization=organization, user__email__iexact=email, is_active=True
    ).exists():
        raise ApiError("Этот сотрудник уже состоит в компании.", 409)
    now = timezone.now()
    existing = Invitation.objects.filter(
        organization=organization,
        email=email,
        accepted_at__isnull=True,
        revoked_at__isnull=True,
    )
    if existing.filter(expires_at__gt=now).exists():
        raise ApiError(
            "Приглашение уже отправлено. Сначала отзовите его для повторной отправки.",
            409,
        )
    existing.update(revoked_at=now)
    token = new_token()
    invitation = Invitation.objects.create(
        organization=organization,
        email=email,
        role=role,
        invited_by=actor,
        token_hash=digest(token),
        expires_at=now + timedelta(days=7),
    )
    audit.record(organization.id, actor, "invitation.created", invitation.id)
    # Письмо ставится в очередь в той же транзакции, что и приглашение.
    (mailer or default_mailer()).send(invitation_email(invitation, token))
    return invitation


def available_invitation(token, lock=False):
    queryset = Invitation.objects.select_related("organization")
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    invitation = queryset.filter(
        token_hash=digest(token),
        accepted_at__isnull=True,
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
    ).first()
    if not invitation:
        raise ApiError(
            "Приглашение недействительно, отозвано или уже использовано.", 404
        )
    return invitation


def _invited_user(invitation, current_user, data):
    if current_user.is_authenticated:
        if current_user.email.lower() != invitation.email:
            raise ApiError("Войдите с почтой, на которую отправлено приглашение.", 403)
        return current_user
    if User.objects.filter(email__iexact=invitation.email).exists():
        raise ApiError("Аккаунт с этой почтой уже есть. Сначала войдите в него.", 409)
    name = clean_text(data.get("name"), "Ваше имя", 120)
    password = check_password(data.get("password"), invitation.email, name)
    return User.objects.create_user(
        email=invitation.email, password=password, name=name
    )


@transaction.atomic
def accept_invitation(token, current_user, data):
    invitation = available_invitation(token, lock=True)
    if invitation.role == Membership.Role.OWNER:
        # Компания блокируется: два приглашения владельца не примутся одновременно.
        Organization.objects.select_for_update().get(pk=invitation.organization_id)
        if has_owner(invitation.organization_id):
            raise ApiError("У компании уже есть владелец.", 409)
    user = _invited_user(invitation, current_user, data)
    membership, created = Membership.objects.get_or_create(
        organization=invitation.organization,
        user=user,
        defaults={"role": invitation.role},
    )
    owner_invite = invitation.role == Membership.Role.OWNER
    if not created and (not membership.is_active or owner_invite):
        membership.role, membership.is_active = invitation.role, True
        membership.save(update_fields=["role", "is_active"])
    # Активному сотруднику обычное приглашение не меняет роль; приглашение
    # владельца назначает владельца компании, у которой его ещё нет.
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["accepted_at"])
    audit.record(invitation.organization_id, user, "invitation.accepted", invitation.id)
    return user, invitation.organization_id


@transaction.atomic
def revoke_invitation(actor, organization_id, invitation_id):
    member = get_membership(actor, organization_id, Perm.MANAGE_TEAM, lock=True)
    invitation = (
        Invitation.objects.select_for_update()
        .filter(pk=invitation_id, organization_id=organization_id)
        .first()
    )
    if not invitation:
        raise ApiError("Приглашение не найдено.", 404)
    if invitation.accepted_at or invitation.revoked_at:
        raise ApiError("Приглашение уже закрыто.", 409)
    require_manages(
        member, invitation.role, "Это приглашение может отозвать только владелец."
    )
    invitation.revoked_at = timezone.now()
    invitation.save(update_fields=["revoked_at"])
    audit.record(organization_id, actor, "invitation.revoked", invitation.id)


def _team_member(organization_id, membership_id):
    target = (
        Membership.objects.select_for_update()
        .select_related("user")
        .filter(pk=membership_id, organization_id=organization_id)
        .first()
    )
    if not target:
        raise ApiError("Сотрудник не найден.", 404)
    return target


@transaction.atomic
def deactivate_member(actor, organization_id, membership_id):
    actor_member = get_membership(actor, organization_id, Perm.MANAGE_TEAM, lock=True)
    target = _team_member(organization_id, membership_id)
    if target.role == Membership.Role.OWNER or target.user_id == actor.pk:
        raise ApiError(
            "Владельца и собственный доступ нельзя отключить через управление командой.",
            403,
        )
    require_manages(
        actor_member, target.role, "Администратора может отключить только владелец."
    )
    target.is_active = False
    target.save(update_fields=["is_active"])
    # Импорт внутри функции: conversations зависит от organizations, не наоборот.
    from crm.conversations.tokens import revoke_user_tokens

    revoke_user_tokens(target.user, organization_id)
    audit.record(organization_id, actor, "membership.deactivated", target.id)


@transaction.atomic
def change_role(actor, organization_id, membership_id, data):
    actor_member = get_membership(actor, organization_id, Perm.MANAGE_ROLES, lock=True)
    target = _team_member(organization_id, membership_id)
    role = data.get("role")
    if role not in INVITABLE_ROLES:
        raise ApiError("Выберите роль администратора, руководителя или менеджера.")
    if target.user_id == actor.pk:
        raise ApiError("Собственную роль изменить нельзя.", 403)
    if not target.is_active:
        raise ApiError("Доступ сотрудника отключён.", 409)
    message = "Недостаточно прав для изменения роли этого сотрудника."
    require_manages(actor_member, target.role, message)
    require_manages(actor_member, role, message)
    if target.role != role:
        target.role = role
        target.save(update_fields=["role"])
        audit.record(organization_id, actor, "membership.role_changed", target.id)
    return target


@transaction.atomic
def set_member_branch(actor, organization_id, membership_id, data):
    """Филиал сотрудника: заявки филиала распределяются его сотрудникам."""
    get_membership(actor, organization_id, Perm.MANAGE_TEAM, lock=True)
    target = _team_member(organization_id, membership_id)
    if not target.is_active:
        raise ApiError("Доступ сотрудника отключён.", 409)
    raw = data.get("branch_id")
    branch = find_branch(organization_id, raw, active=True) if raw else None
    if target.branch_id != (branch.pk if branch else None):
        target.branch = branch
        target.save(update_fields=["branch"])
        audit.record(organization_id, actor, "membership.branch_changed", target.id)
    return target


@transaction.atomic
def transfer_ownership(actor, organization_id, data):
    """Владелец передаёт компанию активному сотруднику и становится администратором.

    Требует текущий пароль. Блокировка компании и уникальный индекс владельца
    исключают двух владельцев при параллельных запросах.
    """
    owner = get_membership(actor, organization_id, Perm.TRANSFER_OWNERSHIP, lock=True)
    password = data.get("password")
    if not isinstance(password, str) or not actor.check_password(password):
        raise ApiError("Неверный пароль.", 403)
    target = _team_member(organization_id, identifier(data.get("membership_id")))
    if target.pk == owner.pk:
        raise ApiError("Вы уже владелец компании.", 409)
    if not target.is_active:
        raise ApiError("Доступ сотрудника отключён.", 409)
    owner.role = Membership.Role.ADMIN
    owner.save(update_fields=["role"])
    target.role = Membership.Role.OWNER
    target.save(update_fields=["role"])
    audit.record(organization_id, actor, "ownership.transferred", target.id)
    return target
