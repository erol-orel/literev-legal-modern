__version__ = "1.16.0"  # semantic-release
from .celery import app as celery_app

__all__ = ("celery_app",)
