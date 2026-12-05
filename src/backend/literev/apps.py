from django.apps import AppConfig


class LiterevConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "literev"

    def ready(self) -> None:
        """Check the LLM settings; connect the research deletion log."""
        from literev.libs import openai_chat
        from literev.libs.research import access_log  # noqa: F401

        openai_chat.check_settings()
