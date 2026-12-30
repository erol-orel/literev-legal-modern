# Register your models here.
from typing import Any, cast

from django.contrib import admin
from django.contrib.admin.utils import unquote
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse

from literev.libs.research.access_log import record_access
from literev.models import (
    AccessCode,
    BillingAccount,
    Cluster,
    ClusterElement,
    Document,
    DossierShare,
    LegalResearch,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRefinement,
    RefinementIteration,
    ResearchAccessLog,
    ResearchCharge,
    ResearchCredit,
    TableChoice,
)

admin.site.register(Project)
admin.site.register(Document)
admin.site.register(Cluster)
admin.site.register(ClusterElement)
admin.site.register(RefinementIteration)
admin.site.register(ProjectRefinement)
admin.site.register(TableChoice)
admin.site.register(ProjectRAG)
admin.site.register(ProjectDocumentRAG)


@admin.register(DossierShare)
class DossierShareAdmin(admin.ModelAdmin):
    """Who sees whose dossiers."""

    list_display = ("owner", "viewer", "created_at")


@admin.register(LegalResearch)
class LegalResearchAdmin(admin.ModelAdmin):
    """Read-only view of legal research, each opening logged.

    The question and the memo hold client facts (professional secrecy):
    opening a research here is logged as a ``view`` in the research access
    log, like reading it through the API. Deleting one is logged by the
    deletion signal (``libs/research/access_log.py``). The list shows no
    question.
    """

    list_display = ("id", "user", "status", "stage", "created_at")
    list_filter = ("status",)
    search_fields = ("id__exact", "user__username")
    date_hierarchy = "created_at"
    list_select_related = ("user",)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: LegalResearch | None = None
    ) -> bool:
        return False

    def change_view(
        self,
        request: HttpRequest,
        object_id: str,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        response = super().change_view(
            request, object_id, form_url, extra_context
        )
        if request.method == "GET" and response.status_code == 200:
            research = self.get_object(request, unquote(object_id))
            if research is not None:
                record_access(
                    cast(User, request.user),
                    research.pk,
                    ResearchAccessLog.ACTION_VIEW,
                    owner=research.user,
                )
        return response


@admin.register(ResearchAccessLog)
class ResearchAccessLogAdmin(admin.ModelAdmin):
    """Read-only view of the research access log.

    Entries are written by the research API, the research admin and the
    deletion signal only; nobody can add, change or delete them here.
    """

    list_display = (
        "created_at",
        "username",
        "action",
        "research_id",
        "owner_username",
    )
    list_filter = ("action", "created_at")
    search_fields = ("username", "owner_username", "research_id__exact")
    date_hierarchy = "created_at"

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: ResearchAccessLog | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: ResearchAccessLog | None = None
    ) -> bool:
        return False


@admin.register(AccessCode)
class AccessCodeAdmin(admin.ModelAdmin):
    """The codes handed out, and what their accounts may use."""

    list_display = (
        "label",
        "code",
        "unlimited",
        "researches",
        "accounts_opened",
        "max_accounts",
        "expires_at",
        "active",
    )
    list_filter = ("active", "unlimited")

    @admin.display(description="Accounts")
    def accounts_opened(self, code: AccessCode) -> int:
        """How many accounts the code opened."""
        return int(code.accounts.count())


@admin.register(BillingAccount)
class BillingAccountAdmin(admin.ModelAdmin):
    """Who pays; tick ``unlimited`` to offer a user free access."""

    list_display = (
        "user",
        "unlimited",
        "access_code",
        "subscription_status",
        "questions_used",
    )
    list_filter = ("unlimited", "subscription_status")
    search_fields = ("user__username", "user__email")
    autocomplete_fields = ("user",)
    readonly_fields = (
        "stripe_customer_id",
        "subscription_id",
        "subscription_status",
        "subscription_ends",
        "trial_granted_at",
    )


@admin.register(ResearchCredit)
class ResearchCreditAdmin(admin.ModelAdmin):
    """Researches given or bought; add one of kind « Gift » to offer some."""

    list_display = ("user", "kind", "remaining", "amount", "expires_at")
    list_filter = ("kind",)
    search_fields = ("user__username", "user__email", "reference")
    autocomplete_fields = ("user",)


@admin.register(ResearchCharge)
class ResearchChargeAdmin(admin.ModelAdmin):
    """What each research was taken from (read-only)."""

    list_display = ("id", "credit", "research_id", "created_at", "refunded_at")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: ResearchCharge | None = None
    ) -> bool:
        return False
