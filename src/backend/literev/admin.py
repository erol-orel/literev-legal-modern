# Register your models here.
from django.contrib import admin
from django.http import HttpRequest

from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    LegalResearch,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRefinement,
    RefinementIteration,
    ResearchAccessLog,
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
admin.site.register(LegalResearch)


@admin.register(ResearchAccessLog)
class ResearchAccessLogAdmin(admin.ModelAdmin):
    """Read-only view of the research access log.

    Entries are written by the research API and the retention purge only;
    nobody can add, change or delete them here.
    """

    list_display = ("created_at", "username", "action", "research_id")
    list_filter = ("action", "created_at")
    search_fields = ("username", "research_id__exact")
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
