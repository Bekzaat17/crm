from django.db.models import Case, Count, F, Max, Prefetch, Q, When
from django.db.models.functions import Coalesce

from crm.sales.selectors import filtered_leads, find_lead

from .models import Conversation, ImportBatch, Message


def ordered_messages(query):
    return (
        query.select_related("delivery")
        .annotate(
            history_time=Case(
                When(
                    conversation__account__provider="waha",
                    then=Coalesce("sent_at", "created_at"),
                ),
                default=F("created_at"),
            )
        )
        .order_by(
            "-batch__created_at", "-position", "-history_time", "-created_at", "-pk"
        )
    )


def lead_conversations(member, lead_id):
    lead = find_lead(member, lead_id)
    return (
        Conversation.objects.filter(lead=lead)
        .annotate(
            total_messages=Count("messages"),
            last_inbound=Max("messages__sent_at", filter=Q(messages__direction="in")),
        )
        .select_related("account", "lead__client", "lead__caller")
        .prefetch_related(
            Prefetch(
                "messages",
                # Импорт — по порядку фрагментов; сообщения каналов — по времени.
                queryset=ordered_messages(Message.objects.all())[:200],
                to_attr="recent_messages",
            ),
            Prefetch(
                "imports",
                queryset=ImportBatch.objects.select_related("imported_by").order_by(
                    "-created_at"
                )[:10],
                to_attr="recent_imports",
            ),
        )
        .order_by("-updated_at")
    )


def lead_search(member, query, limit=20):
    return (
        filtered_leads(member, {"q": query})
        .select_related("client", "stage")
        .order_by("-updated_at", "id")[:limit]
    )
