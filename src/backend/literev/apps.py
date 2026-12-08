from django.apps import AppConfig


class LiterevConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "literev"

    def ready(self) -> None:
        """Check the LLM settings; connect the signal receivers.

        The research deletion log, and the e-mail address recorded at
        sign-in for users created outside allauth.
        """
        from literev.libs import account_emails, openai_chat  # noqa: F401
        from literev.libs.research import access_log  # noqa: F401

        openai_chat.check_settings()
