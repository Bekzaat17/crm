"""Реестр моделей приложения crm. Модели принадлежат доменным пакетам."""

from crm.accounts.models import User, UserManager
from crm.aftercare.models import AftercareCase, AftercareCheckin
from crm.assistant.models import (
    AIControl,
    AssistantRun,
    AssistantSettings,
    CreditEntry,
    KnowledgeVector,
    ReviewRequest,
    UsageAttempt,
)
from crm.automation.models import Scenario, ScenarioRun
from crm.channels.models import ChannelAccount, ChannelDelivery, ChatAlias, HistoryItem
from crm.conversations.models import (
    Conversation,
    ExtensionToken,
    ImportBatch,
    Message,
)
from crm.core.models import RateLimitBucket
from crm.events.models import DomainEvent, EventDelivery
from crm.intake.models import (
    DistributionRule,
    DistributionTurn,
    LeadAttribution,
    WebForm,
)
from crm.integrations.models import AdmissionTransfer, DeliveryAttempt, RehubCenter
from crm.notifications.models import (
    Notification,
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
from crm.work.models import FollowUpTask, ShiftTransfer

__all__ = [
    "AftercareCase",
    "AftercareCheckin",
    "AIControl",
    "UsageAttempt",
    "KnowledgeVector",
    "CreditEntry",
    "ReviewRequest",
    "AssistantRun",
    "AssistantSettings",
    "ChatAlias",
    "HistoryItem",
    "ChannelAccount",
    "ChannelDelivery",
    "Conversation",
    "DomainEvent",
    "EventDelivery",
    "ExtensionToken",
    "ImportBatch",
    "Message",
    "Notification",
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
    "DistributionTurn",
    "FollowUpTask",
    "ShiftTransfer",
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
