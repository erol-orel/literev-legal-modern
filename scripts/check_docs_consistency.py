"""Check that the docs name what the code defines (a pre-commit hook).

Three checks, each a mechanical comparison:

- every environment variable the settings read (``src/backend/config``) is
  named in ``docs/services/configuration.md`` and listed in ``.env.tpl``
  (except :data:`NOT_IN_TEMPLATE`: variables an empty value would break);
- every management command (``literev/management/commands``) is named in
  ``docs/services/django.md``;
- every ``makim <group>.<task>`` in the docs, ``AGENTS.md`` and ``README.md``
  is a task of ``.makim.yaml`` (the changelog, a history, excepted).

Exit status 1 with one line per problem, 0 when everything matches.
"""

from __future__ import annotations

import re
import sys

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SETTINGS_DIR = REPO_ROOT / "src/backend/config"
COMMANDS_DIR = REPO_ROOT / "src/backend/literev/management/commands"
CONFIGURATION_DOC = REPO_ROOT / "docs/services/configuration.md"
DJANGO_DOC = REPO_ROOT / "docs/services/django.md"
ENV_TEMPLATE = REPO_ROOT / ".env.tpl"
MAKIM_FILE = REPO_ROOT / ".makim.yaml"

# Variables left out of .env.tpl on purpose: the template renders an unset
# variable as an empty value, which these readers would take instead of their
# default (or refuse).
NOT_IN_TEMPLATE = {
    # env() returns "" instead of "optional".
    "ACCOUNT_EMAIL_VERIFICATION",
    # Built from REDIS_*; set by the test settings only.
    "CELERY_BROKER_URL",
    "CELERY_RESULT_BACKEND",
    "REDIS_URL",
    # env.bool("") is false: an empty value would turn the header off.
    "DJANGO_SECURE_CONTENT_TYPE_NOSNIFF",
    "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS",
    # env.int("") raises.
    "LIMIT_NUMBER_ITERATIONS",
    "LIMIT_NUMBER_REFINEMENTS",
    # An empty value would make the empty query the whole-corpus marker.
    "PROCESS_ALL_CORPUS_QUERY",
}

# A call that reads one variable: os.environ.get("X"), os.getenv("X"),
# env("X"), env.bool("X"), _env_int("X"), env_rate("X"), ...
ENV_READ = re.compile(
    r"""(?<![\w.])(?:os\.environ\.get|os\.getenv|_?env(?:_[a-z]+)?"""
    r"""(?:\.[a-z]+)?)\(\s*["']([A-Z][A-Z0-9_]+)["']"""
)
MAKIM_CALL = re.compile(r"\bmakim\s+([a-z][a-z0-9_-]*)\.([a-z][a-z0-9_-]*)")


def _without_comments(text: str) -> str:
    """Drop Python comment lines (commented-out settings are not read)."""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def settings_variables() -> set[str]:
    """Return the environment variables read under ``src/backend/config``.

    Returns
    -------
    set[str]
        Variable names.
    """
    names: set[str] = set()
    for path in sorted(SETTINGS_DIR.rglob("*.py")):
        names.update(ENV_READ.findall(_without_comments(path.read_text())))
    return names


def check_environment_variables() -> list[str]:
    """Return the variables missing from the configuration doc or template.

    Returns
    -------
    list[str]
        One message per missing entry.
    """
    doc = CONFIGURATION_DOC.read_text()
    template = ENV_TEMPLATE.read_text()
    problems: list[str] = []
    for name in sorted(settings_variables()):
        if f"`{name}`" not in doc:
            problems.append(
                f"{name}: read by the settings, not named in "
                f"{CONFIGURATION_DOC.relative_to(REPO_ROOT)}"
            )
        listed = re.search(rf"^{name}=", template, re.MULTILINE) is not None
        if not listed and name not in NOT_IN_TEMPLATE:
            problems.append(f"{name}: read by the settings, not in .env.tpl")
    for name in sorted(NOT_IN_TEMPLATE - settings_variables()):
        problems.append(f"{name}: in NOT_IN_TEMPLATE but no longer read")
    return problems


def check_management_commands() -> list[str]:
    """Return the management commands ``docs/services/django.md`` omits.

    Returns
    -------
    list[str]
        One message per command.
    """
    doc = DJANGO_DOC.read_text()
    return [
        f"{path.stem}: management command not named in "
        f"{DJANGO_DOC.relative_to(REPO_ROOT)}"
        for path in sorted(COMMANDS_DIR.glob("*.py"))
        if not path.stem.startswith("_")
        and re.search(rf"\b{re.escape(path.stem)}\b", doc) is None
    ]


def makim_tasks() -> set[str]:
    """Return every ``group.task`` defined in ``.makim.yaml``.

    Returns
    -------
    set[str]
        Task names.
    """
    config = yaml.safe_load(MAKIM_FILE.read_text())
    return {
        f"{group}.{task}"
        for group, body in (config.get("groups") or {}).items()
        for task in (body.get("tasks") or {})
    }


def check_makim_references() -> list[str]:
    """Return the ``makim`` calls in the docs that name no existing task.

    Returns
    -------
    list[str]
        One message per unknown task and file.
    """
    tasks = makim_tasks()
    docs = REPO_ROOT / "docs"
    changelog = docs / "changelog.md"
    documents = [
        *(path for path in sorted(docs.rglob("*.md")) if path != changelog),
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "README.md",
    ]
    problems: list[str] = []
    for path in documents:
        if not path.exists():
            continue
        for group, task in sorted(set(MAKIM_CALL.findall(path.read_text()))):
            if f"{group}.{task}" not in tasks:
                problems.append(
                    f"{path.relative_to(REPO_ROOT)}: makim {group}.{task} "
                    "is not a task of .makim.yaml"
                )
    return problems


def main() -> int:
    """Run the three checks and print every problem.

    Returns
    -------
    int
        1 when a check found a problem, else 0.
    """
    problems = [
        *check_environment_variables(),
        *check_management_commands(),
        *check_makim_references(),
    ]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
