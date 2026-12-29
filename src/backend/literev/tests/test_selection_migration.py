"""Migration 0041: open selections tied to their iteration, no duplicate."""

from __future__ import annotations

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("literev", "0040_selection_iteration")]
AFTER = [("literev", "0042_table_choice_unique")]
LATEST = [("literev", "0043_blank_none_words")]


def _migrate(target):
    executor = MigrationExecutor(connection)
    executor.migrate(target)
    return MigrationExecutor(connection).loader.project_state(target).apps


class SelectionRowsMigrationTests(TransactionTestCase):
    def setUp(self) -> None:
        apps = _migrate(BEFORE)
        self.addCleanup(_migrate, LATEST)
        self.models = {
            name: apps.get_model("literev", name)
            for name in (
                "Project",
                "Document",
                "ProjectRefinement",
                "RefinementIteration",
                "TableChoice",
            )
        }
        user_model = apps.get_model("auth", "User")
        self.user = user_model.objects.create(username="a")
        self.other = user_model.objects.create(username="b")
        self.project = self.models["Project"].objects.create(name="P")
        self.ids = [
            self.models["Document"].objects.create(project=self.project).pk
            for _ in range(3)
        ]

    def _iteration(self, owner, checked, ids=None):
        refinement = self.models["ProjectRefinement"].objects.create(
            project=self.project, owner=owner, name="r"
        )
        return self.models["RefinementIteration"].objects.create(
            refinement=refinement,
            checked_documents_ids=checked,
            result_documents_ids=self.ids if ids is None else ids,
        )

    def _rows(self, user, verdicts) -> None:
        for document_id, verdict in verdicts:
            self.models["TableChoice"].objects.create(
                user=user,
                project=self.project,
                document_id=document_id,
                is_check=verdict,
            )

    def test_verdicts_survive(self) -> None:
        a, b, c = self.ids
        self._iteration(self.user, [a])
        mine = self._iteration(self.user, [a])
        self._iteration(self.user, [a, b])
        theirs = self._iteration(self.other, [a])
        # Opened twice at once: two rows per decision, one with a verdict.
        self._rows(
            self.user,
            [
                (a, True),
                (b, None),
                (c, False),
                (a, None),
                (b, None),
                (c, None),
            ],
        )
        # The best decisions, chosen for a question: no iteration's.
        self._rows(self.other, [(b, True)])

        apps = _migrate(AFTER)
        rows = apps.get_model("literev", "TableChoice").objects
        self.assertEqual(
            list(
                rows.filter(user_id=self.user.pk)
                .order_by("document_id")
                .values_list("document_id", "is_check", "iteration_id")
            ),
            [(a, True, mine.pk), (b, None, mine.pk), (c, False, mine.pk)],
        )
        self.assertEqual(
            list(
                rows.filter(user_id=self.other.pk).values_list(
                    "document_id", "is_check", "iteration_id"
                )
            ),
            [(b, True, None)],
        )
        iterations = apps.get_model("literev", "RefinementIteration").objects
        self.assertEqual(iterations.get(pk=mine.pk).refused_documents_ids, [c])
        self.assertEqual(
            iterations.get(pk=theirs.pk).refused_documents_ids, []
        )

    def test_it_can_be_undone(self) -> None:
        self._iteration(self.user, [])
        self._rows(self.user, [(self.ids[0], None)])
        _migrate(AFTER)
        apps = _migrate([("literev", "0039_project_progress_at")])
        self.assertEqual(
            apps.get_model("literev", "TableChoice").objects.count(), 1
        )


class BlankNoneWordsMigrationTests(TransactionTestCase):
    def test_only_the_bare_word_is_blanked(self) -> None:
        self.addCleanup(_migrate, LATEST)
        apps = _migrate(AFTER)
        project = apps.get_model("literev", "Project").objects.create(name="P")
        documents = apps.get_model("literev", "Document").objects
        bare = documents.create(project=project, standards="None")
        kept = documents.create(project=project, standards="CO.336;None.1")
        _migrate(LATEST)
        self.assertEqual(documents.get(pk=bare.pk).standards, "")
        self.assertEqual(documents.get(pk=kept.pk).standards, "CO.336;None.1")
