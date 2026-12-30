from django.apps import AppConfig


class LiterevConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "literev"

    def ready(self) -> None:
        """Check the LLM settings; connect the signal receivers; point the
        statute catalogue at ``FEDLEX_CATALOGUE_PATH``.

        The research deletion log, the files and tasks that go with a deleted
        project, and the e-mail address recorded at sign-in for users
        created outside allauth.
        """
        from literev.libs import (  # noqa: F401
            account_emails,
            openai_chat,
            project_cleanup,
            statutes,
        )
        from literev.libs.billing import payments  # noqa: F401
        from literev.libs.research import access_log  # noqa: F401

        openai_chat.check_settings()
        statutes.use_catalogue_setting()
