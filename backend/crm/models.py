"""Реестр моделей приложения crm. Модели принадлежат доменным пакетам."""

from crm.accounts.models import User, UserManager
from crm.aftercare.models import AftercareCase, AftercareCheckin
from crm.assistant.models import AssistantRun, AssistantSettings
from crm.automation.models import Scenario, ScenarioRun
from crm.channels.models import ChannelAccount, ChannelDelivery
from crm.conversations.models import (
    Conversation,
    ExtensionToken,
    ImportBatch,
    Message,
)
from crm.core.models import RateLimitBucket
from crm.events.models import DomainEvent, EventDelivery
from crm.intake.models import DistributionRule, LeadAttribution, WebForm
from crm.integrations.models import AdmissionTransfer, DeliveryAttempt, RehubCenter
from crm.notifications.models import (
    NotificationPreference,
    OutboundMessage,
    PushSubscription,
    ReminderDispatch,
    TelegramCursor,
    TelegramLink,
    TelegramLinkToken,
)
from crm.organizations.models import (
    AuditEvent,
    Branch,
    Invitation,
    Membership,
    Organization,
)
from crm.sales.models import (
    Client,
    Lead,
    LeadActivity,
    LeadSource,
    LeadStageChange,
    PipelineStage,
    RelatedContact,
)
from crm.work.models import FollowUpTask

__all__ = [
    "AftercareCase",
    "AftercareCheckin",
    "AssistantRun",
    "AssistantSettings",
    "ChannelAccount",
    "ChannelDelivery",
    "Conversation",
    "DomainEvent",
    "EventDelivery",
    "ExtensionToken",
    "ImportBatch",
    "Message",
    "NotificationPreference",
    "OutboundMessage",
    "PushSubscription",
    "ReminderDispatch",
    "TelegramCursor",
    "TelegramLink",
    "TelegramLinkToken",
    "AdmissionTransfer",
    "AuditEvent",
    "Branch",
    "Client",
    "DeliveryAttempt",
    "DistributionRule",
    "FollowUpTask",
    "Invitation",
    "Lead",
    "LeadActivity",
    "LeadAttribution",
    "LeadSource",
    "LeadStageChange",
    "Membership",
    "Organization",
    "PipelineStage",
    "RateLimitBucket",
    "RehubCenter",
    "RelatedContact",
    "Scenario",
    "ScenarioRun",
    "User",
    "WebForm",
    "UserManager",
]
