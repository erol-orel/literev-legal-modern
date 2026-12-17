"""The task that maps a project's decisions into themes (``libs.themes``)."""

import logging

from config.celery import app
from literev.libs.themes import build_themes
from literev.libs.utils import update_task_code
from literev.models import Project

logger = logging.getLogger(__name__)


@app.task(bind=True)
def back_building_themes(self, project_id: int) -> None:
    """Map the project's collected decisions into themes, then mark the
    project finished, the map built or not (the decisions stay usable)."""
    project = Project.objects.filter(id=project_id).first()
    if project is None:
        return
    project.step = "themes"
    project.save(update_fields=["step"])
    update_task_code(project, self.request.id)
    try:
        build_themes(project)
    except Exception:
        logger.exception("Themes of project %s failed.", project_id)
    Project.objects.filter(id=project_id).update(
        step="",
        actual_task_code="",
        is_finish=True,
        is_running=False,
    )
