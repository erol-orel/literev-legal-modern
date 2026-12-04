from django.apps import AppConfig


class LiterevConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "literev"

    def ready(self) -> None:
        """Connect the signal that logs every research deletion."""
        from literev.libs.research import access_log  # noqa: F401
