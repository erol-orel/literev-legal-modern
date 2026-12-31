__version__ = "1.27.1"  # semantic-release
from .celery import app as celery_app

__all__ = ("celery_app",)
