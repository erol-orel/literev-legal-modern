import datetime

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Project(models.Model):
    # Deleted with its user's account, like the research: its name and its
    # question tell about their clients.
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, default=None
    )
    name = models.CharField(max_length=256, default="No name")
    creation_date = models.DateField(default=datetime.date(1900, 1, 1))
    query = models.CharField(max_length=4096)
    natural_language_query = models.CharField(
        max_length=4096, default="", blank=True, null=True
    )
    range_begin_date = models.DateField(default=datetime.date(1900, 1, 1))
    range_end_date = models.DateField(default=datetime.date(1900, 1, 1))
    total_documents = models.IntegerField(default=0)
    selected_indices = models.JSONField(default=list)
    step = models.CharField(max_length=256, default="getting_documents")
    step_number = models.IntegerField(default=0)
    is_finish = models.BooleanField(default=False)
    is_running = models.BooleanField(default=False)
    # When a running pipeline last made progress (each step, collected page
    # and embedding batch): a project silent for PROJECT_STALE_AFTER_S is
    # marked failed (``literev.libs.project_listing.expire_stalled_projects``).
    progress_at = models.DateTimeField(null=True, blank=True)
    best_dbcv = models.FloatField(default=0.0)
    actual_task_code = models.CharField(max_length=256, default="", blank=True)
    # The research whose decisions found this project analyses (the dossier's
    # « Jurisprudence » and « Analyse » tabs, ADR 0008); deleted with it. A
    # project of the keyword search has none and is a dossier of its own.
    research = models.ForeignKey(
        "LegalResearch",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="analyses",
    )
    # The decisions such a project collects instead of running ``query``:
    # ``[{"source", "record_key", "rank"}]``, best first.
    seed_decisions = models.JSONField(default=list, blank=True)


class Document(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    chamber = models.CharField(
        max_length=256, default="", null=True, blank=True
    )
    record_key = models.CharField(
        max_length=256, default="no-record-key", null=True, blank=True
    )  # unique identifier from raw json corpus, it is used in ElasticSearch
    decision_type = models.CharField(
        max_length=256, default="", null=True, blank=True
    )
    decision_date = models.DateField(
        default=datetime.date(1900, 1, 1), null=True, blank=True
    )  # Some docs have it as a None
    procedure_type = models.CharField(max_length=256, default="")
    descriptors = models.TextField(default="", null=True, blank=True)
    # normes: the provisions a decision cites, which can run past any fixed
    # length (a long Geneva ``normes`` list failed with a DataError at 512).
    standards = models.TextField(default="", null=True, blank=True)
    result = models.CharField(
        max_length=256, default="", null=True, blank=True
    )
    raw_document_id = models.CharField(
        max_length=256, default="", null=True, blank=True
    )
    raw_document_text = models.TextField(
        default="", null=True, blank=True
    )  # added for debugging
    document_html_text = models.TextField(
        default="", null=True, blank=True
    )  # added for rendering html
    prepared_for_ngrams = models.TextField(default="", null=True, blank=True)
    preprocessed_document = models.TextField(default="", null=True, blank=True)
    procedure_year = models.DateField(
        default=datetime.date(1900, 1, 1), null=True, blank=True
    )
    language = models.CharField(
        max_length=8, default="", null=True, blank=True
    )  # de / fr / it (from the source feed), empty when unknown


class Cluster(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    order = models.IntegerField(default=-1)
    # TF-IDF keywords, comma-separated; also the key the topic filter and the
    # colour map use.
    topic = models.CharField(max_length=8196)
    # Short LLM-written title (3-6 words), written with the summary; empty
    # for clusters described before labels existed or when the call failed.
    label = models.CharField(max_length=128, default="", blank=True)
    summary = models.TextField(default="")


class ClusterElement(models.Model):
    pos_x = models.FloatField()
    pos_y = models.FloatField()
    document = models.ForeignKey(Document, on_delete=models.CASCADE)
    cluster = models.ForeignKey(Cluster, on_delete=models.CASCADE)


class TableChoice(models.Model):
    """One decision of the selection a user has open in a project.

    A user has one open selection per project: a working copy of
    ``iteration`` (empty for the top decisions chosen for a question, which
    belong to no refinement). The iteration keeps every verdict, so opening
    another one replaces these rows and loses nothing.
    """

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, default=None, null=True, blank=True
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    document = models.ForeignKey(Document, on_delete=models.CASCADE)
    iteration = models.ForeignKey(
        "RefinementIteration", on_delete=models.SET_NULL, null=True, blank=True
    )
    to_display = models.BooleanField(default=True)
    is_initial = models.BooleanField(default=True)
    is_check = models.BooleanField(null=True)

    class Meta:
        # The document-triage flow filters TableChoice by (user, project) on
        # nearly every interaction; a composite index turns those repeated
        # per-project lookups into an index scan. Django already indexes the
        # individual `document` / `project` / `user` FK columns.
        indexes = [
            models.Index(
                fields=["project", "user"], name="literev_tc_project_user_idx"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "project", "document"],
                name="literev_table_choice_unique",
            ),
        ]


class ProjectRefinement(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=1024)
    origin = models.ForeignKey(
        "ProjectRefinement", on_delete=models.SET_NULL, null=True, blank=True
    )
    filters = models.JSONField(default=dict)


class RefinementIteration(models.Model):
    refinement = models.ForeignKey(ProjectRefinement, on_delete=models.CASCADE)
    parent_iteration = models.ForeignKey(
        "RefinementIteration", on_delete=models.SET_NULL, null=True, blank=True
    )
    number_documents = models.IntegerField(default=0)
    checked_documents_ids = models.JSONField(default=list)
    # The decisions refused (« non »); the others are undecided.
    # A database default too: a release from before this field (a rollback)
    # still creates iterations.
    refused_documents_ids = models.JSONField(default=list, db_default=[])
    excluded_documents_ids = models.JSONField(default=list)
    new_neighbors_ids = models.JSONField(default=list)
    result_documents_ids = models.JSONField(default=list)


class ProjectRAG(models.Model):
    """
    Model representing a RAG (Retrieval-Augmented Generation) record for a specific project.

    Fields:
        project (ForeignKey): Points to the related Project model.
        user (ForeignKey): Who asked the question; with the project's owner,
            the only one who may delete it (empty for the runs of before).
        query (CharField): The query used for the RAG.
        created_at (DateTimeField): Timestamp of when this data was created.
        status (CharField): Indicates the current status of the RAG, either 'completed' or 'in-progress'.
    """

    STATUS_CHOICES = [
        ("in-progress", "In Progress"),
        ("questioning_documents", "Generating Answers"),
        ("generating_scores", "Scoring Answers"),
        ("generating_summary", "Creating General Summary"),
        ("generating_statistics", "Generating Statistics"),
        ("tagging_considerations", "Tagging Considerations"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]

    project = models.ForeignKey(
        "Project", on_delete=models.CASCADE, related_name="project_rags"
    )
    # Who asked: the question goes with their account, also when asked on a
    # dossier shared with them.
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="project_rags",
    )
    # A project's own question can be a research question (up to
    # QUESTION_MAX_LENGTH) or a search's natural-language query (4096).
    query = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(
        max_length=30, choices=STATUS_CHOICES, default="in-progress"
    )
    summary_answer = models.TextField(null=True, blank=True)

    num_documents = models.PositiveIntegerField(default=0)  # Total selected
    valid_answer_count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return (
            f"ProjectRAG for Project ID {self.project.id} - "
            f"Query: {self.query} - Status: {self.status}"
        )


class ProjectDocumentRAG(models.Model):
    """
    Model representing the items associated with a specific ProjectRAG entry.

    Fields:
        project_rag (ForeignKey): Points to the related ProjectRAG.
        document (ForeignKey): Points to the related Document.
        citation (TextField): A sentence or paragraph as a citation.
        answer (TextField): The answer generated from the RAG.
        from_full_text (BooleanField): Indicates if the answer was generated from the PDF.
    """

    project_rag = models.ForeignKey(
        ProjectRAG, on_delete=models.CASCADE, related_name="documents"
    )
    document = models.ForeignKey(
        "Document", on_delete=models.CASCADE, related_name="document_rags"
    )
    citation = models.TextField()
    citation_context = models.JSONField(default=list)
    answer = models.TextField()
    # answer_section = models.JSONField(default=dict) # To store answers form sections
    confidence_score = models.FloatField(default=None, null=True, blank=True)

    def __str__(self) -> str:
        return (
            f"ProjectDocumentRAG for ProjectRAG ID {self.project_rag.id} - "
            f"Document ID {self.document.id}"
        )


class ProjectRAGStats(models.Model):
    """
    Stores classification statistics for closed-ended ProjectRAG questions.

    Linked to ProjectRAG via OneToOneField.
    """

    project_rag = models.OneToOneField(
        ProjectRAG, on_delete=models.CASCADE, related_name="stats"
    )

    classification_stats = models.JSONField(default=dict)

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, default=None
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Stats for ProjectRAG ID {self.project_rag.id}"


class LegalResearch(models.Model):
    """One run of the legal research assistant (see docs/legal-research.md).

    A lawyer's question goes in; the Celery task ``run_legal_research`` plans
    the searches, reads the retrieved statutes and decisions and stores the
    resulting memo JSON in ``result``. ``stage`` / ``progress`` / ``message``
    mirror the engine's progress callback so the frontend can poll them;
    ``preview`` holds the engine's latest partial results while it runs and
    is cleared once it ends. ``parent`` links a follow-up question to the
    research it builds on. ``facts`` holds the lawyer's answers to the key
    questions asked before the run (``[{"question", "answer"}]``), which the
    engine reads after the question.
    """

    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_RUNNING, "Running"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
    ]
    ACTIVE_STATUSES = (STATUS_PENDING, STATUS_RUNNING)

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="legal_researches"
    )
    question = models.TextField()
    facts = models.JSONField(default=list, blank=True)
    title = models.CharField(max_length=255, blank=True, default="")
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="follow_ups",
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    stage = models.CharField(max_length=32, blank=True, default="planning")
    progress = models.PositiveSmallIntegerField(default=0)
    message = models.CharField(max_length=500, blank=True, default="")
    error = models.TextField(blank=True, default="")
    options = models.JSONField(default=dict, blank=True)
    preview = models.JSONField(null=True, blank=True)
    result = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["user", "created_at"],
                name="literev_research_user_idx",
            ),
        ]

    def __str__(self) -> str:
        # No question text: this string lands in the admin's history
        # (django_admin_log), which outlives the research.
        return f"LegalResearch {self.pk} ({self.status})"


class ResearchAccessLog(models.Model):
    """Who did what with a research, and when (never the question).

    Written by the research API and the admin (``record_access`` in
    ``libs/research/access_log.py``) and, for every deletion whatever its
    path (API, admin, user deletion, retention purge), by a ``pre_delete``
    signal. Readable in the Django admin only. ``user`` is who acted (empty
    for the system); ``owner_*`` is whose research it was. ``research_id``
    is not a foreign key, so the log of a research outlives it; it is empty
    for a ``list``.
    """

    ACTION_CREATE = "create"
    ACTION_LIST = "list"
    ACTION_VIEW = "view"
    ACTION_EXPORT = "export"
    ACTION_FEEDBACK = "feedback"
    ACTION_RERUN = "rerun"
    ACTION_DELETE = "delete"
    ACTION_PURGE = "purge"
    ACTION_ANALYSE = "analyse"
    ACTION_CHOICES = [
        (ACTION_CREATE, "Created"),
        (ACTION_LIST, "Listed their research"),
        (ACTION_VIEW, "Viewed"),
        (ACTION_EXPORT, "Exported (Word or PDF)"),
        (ACTION_FEEDBACK, "Gave feedback"),
        (ACTION_RERUN, "Re-ran"),
        (ACTION_DELETE, "Deleted"),
        (ACTION_PURGE, "Deleted by the retention purge"),
        (ACTION_ANALYSE, "Started its corpus analysis"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="research_access_logs",
    )
    # The username at the time, kept when the account is deleted.
    username = models.CharField(max_length=150, blank=True, default="")
    research_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True
    )
    action = models.CharField(max_length=16, choices=ACTION_CHOICES)
    # The research owner's id and username, kept when the account is deleted.
    owner_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    owner_username = models.CharField(max_length=150, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        target = (
            f"research {self.research_id}"
            if self.research_id is not None
            else "research list"
        )
        return (
            f"{self.username or 'system'} {self.action} {target} "
            f"at {self.created_at:%Y-%m-%d %H:%M:%S}"
        )


class ResearchFeedback(models.Model):
    """A lawyer's feedback on a research memo (docs/legal-research.md).

    One row per research and user. ``rating`` is ``1`` (useful), ``-1`` (not
    useful) or ``None``; ``not_relevant`` lists the ids (``S3``) of the
    memo's decisions the lawyer flagged as not relevant to the question.
    Exported by ``manage.py export_research_feedback`` to grow the research
    gold set.
    """

    RATING_USEFUL = 1
    RATING_NOT_USEFUL = -1
    RATING_CHOICES = [
        (RATING_USEFUL, "Useful"),
        (RATING_NOT_USEFUL, "Not useful"),
    ]

    research = models.ForeignKey(
        LegalResearch, on_delete=models.CASCADE, related_name="feedback"
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="research_feedback"
    )
    rating = models.SmallIntegerField(
        choices=RATING_CHOICES, null=True, blank=True
    )
    comment = models.TextField(blank=True, default="")
    not_relevant = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["research", "user"],
                name="literev_research_feedback_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"ResearchFeedback {self.pk} on research {self.research_id}"


class DossierShare(models.Model):
    """``viewer`` sees every dossier of ``owner`` as if it were their own.

    Research and corpus projects alike, the ones the owner makes later too;
    only the owner deletes or restarts them. Set in the admin.
    """

    owner = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="dossier_shares"
    )
    viewer = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="shared_dossiers"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["owner_id", "viewer_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "viewer"],
                name="literev_dossier_share_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"Dossiers of user {self.owner_id} shared with {self.viewer_id}"


class AccessCode(models.Model):
    """A sign-up code the administrator hands out: what its accounts may use.

    ``unlimited`` accounts never pay; the others start with ``researches``
    researches (docs/billing.md).
    """

    code = models.CharField(max_length=100, unique=True)
    label = models.CharField(max_length=200, blank=True, default="")
    unlimited = models.BooleanField(default=True)
    researches = models.PositiveIntegerField(default=0)
    max_accounts = models.PositiveIntegerField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.label or f"code {self.pk}"


class BillingAccount(models.Model):
    """How a user pays: never (``unlimited``), or by credits.

    ``questions_used`` counts the questions asked to decisions and the
    keyword analyses, which the credits bought allow
    (``BILLING_QUESTIONS_PER_RESEARCH``).
    """

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="billing"
    )
    unlimited = models.BooleanField(default=False)
    access_code = models.ForeignKey(
        AccessCode,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accounts",
    )
    trial_granted_at = models.DateTimeField(null=True, blank=True)
    questions_used = models.PositiveIntegerField(default=0)
    stripe_customer_id = models.CharField(
        max_length=255, blank=True, default="", db_index=True
    )
    subscription_id = models.CharField(max_length=255, blank=True, default="")
    subscription_status = models.CharField(
        max_length=32, blank=True, default=""
    )
    subscription_ends = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"billing of user {self.user_id}"


class ResearchCredit(models.Model):
    """Researches a user may start: given, or paid for.

    ``reference`` is the Stripe object that paid for them (a checkout
    session, an invoice): unique, so an event delivered twice grants once.
    """

    KIND_TRIAL = "trial"
    KIND_CODE = "code"
    KIND_PURCHASE = "purchase"
    KIND_SUBSCRIPTION = "subscription"
    KIND_GIFT = "gift"
    KIND_CHOICES = [
        (KIND_TRIAL, "Trial"),
        (KIND_CODE, "Access code"),
        (KIND_PURCHASE, "Purchase"),
        (KIND_SUBSCRIPTION, "Subscription"),
        (KIND_GIFT, "Gift"),
    ]

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="research_credits"
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    amount = models.PositiveIntegerField()
    remaining = models.PositiveIntegerField()
    expires_at = models.DateTimeField(null=True, blank=True)
    reference = models.CharField(
        max_length=255, unique=True, null=True, blank=True, default=None
    )
    payment_intent = models.CharField(
        max_length=255, blank=True, default="", db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(remaining__lte=models.F("amount")),
                name="literev_credit_remaining_within_amount",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.remaining}/{self.amount}"


class ResearchCharge(models.Model):
    """One research taken from a credit; given back when it failed."""

    credit = models.ForeignKey(
        ResearchCredit, on_delete=models.CASCADE, related_name="charges"
    )
    research = models.ForeignKey(
        LegalResearch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="charges",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    refunded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"charge {self.pk} on credit {self.credit_id}"
