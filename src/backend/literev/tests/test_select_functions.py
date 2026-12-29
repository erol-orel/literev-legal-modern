import json

from django.test import (
    SimpleTestCase,
    TransactionTestCase,
    override_settings,
)

from literev.libs.select_functions import (
    get_filtered_document,
    get_filters,
    validate_filters,
)
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
)

CLUSTERING_MIN_DOCUMENTS_TEST = 3


@override_settings(CLUSTERING_MIN_DOCUMENTS=CLUSTERING_MIN_DOCUMENTS_TEST)
class RefinementFilterTests(TransactionTestCase):
    def setUp(self):
        """Set up test data for refinement workflow tests."""
        self.project = Project.objects.create(name="licenciements 2000-2024")
        self.cluster = Cluster.objects.create(
            project=self.project,
            topic="administratif, résiliation, notification, proportionnalité",
            summary="Résumé sur les licenciements dans les hôpitaux.",
        )

        self.doc1 = Document.objects.create(
            project=self.project,
            standards="Cst.29.al2;LPAC.20;RPAC.44A;CO.336c.al1.letb",
            descriptors="FONCTIONNAIRE;LICENCIEMENT ADMINISTRATIF;JUSTE MOTIF",
            result="PARTIELMNT ADMIS",
            decision_type="ATA/1060/2020",
            decision_date="2020-10-27",
        )
        self.doc2 = Document.objects.create(
            project=self.project,
            standards="Cst.29.al2;LPAC.22;RPAC.20;LPol.1.al2",
            descriptors="POLICE;RÉSILIATION;MOTIF;PROPORTIONNALITÉ",
            result="REJETE",
            decision_type="ATA/1189/2022",
            decision_date="2022-11-29",
        )
        self.doc3 = Document.objects.create(
            project=self.project,
            standards="LPA.46;LPA.47;LPA.62",
            descriptors="NOTIFICATION IRRÉGULIÈRE;PRINCIPE DE LA BONNE FOI;CALCUL DU DÉLAI",
            result="IRRECEVABLE",
            decision_type="ATA/220/2012",
            decision_date="2012-04-17",
        )

        self.doc4 = Document.objects.create(
            project=self.project,
            standards="LPAC.21.al3;LPAC.22;RPAC.46A;Cst.36.al3",
            descriptors="DROIT DE LA FONCTION PUBLIQUE;LICENCIEMENT ADMINISTRATIF;RECONVERSION PROFESSIONNELLE",
            result="ACCORDE",
            decision_type="ATA/1261/2018",
            decision_date="2018-11-27",
        )

        ClusterElement.objects.create(
            pos_x=1.0, pos_y=1.0, document=self.doc1, cluster=self.cluster
        )
        ClusterElement.objects.create(
            pos_x=2.0, pos_y=2.0, document=self.doc2, cluster=self.cluster
        )
        ClusterElement.objects.create(
            pos_x=3.0, pos_y=3.0, document=self.doc3, cluster=self.cluster
        )
        ClusterElement.objects.create(
            pos_x=4.0, pos_y=4.0, document=self.doc4, cluster=self.cluster
        )

    def test_get_filters_valid(self):
        """Test valid filter extraction from POST data."""
        post_data = {
            "filter-union-0": json.dumps({"Topic": ["administratif"]}),
            "filter-exclude-0": json.dumps({"Norm": ["LPAC.20"]}),
        }
        expected_filters = {
            "filter-union-0": {"Topic": ["administratif"]},
            "filter-exclude-0": {"Norm": ["LPAC.20"]},
        }
        self.assertEqual(get_filters(post_data), expected_filters)

    def test_filter_by_topic(self):
        """Test filtering by Topic."""
        filters = {"filter-union-0": {"Topic": ["administratif"]}}
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [
            self.doc1.id,
            self.doc2.id,
            self.doc3.id,
            self.doc4.id,
        ]
        self.assertEqual(sorted(result_docs), sorted(expected_docs))

    def test_filter_by_norm(self):
        """Test filtering by Norm."""
        filters = {"filter-union-0": {"Norm": ["LPAC.20"]}}
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc1.id]
        self.assertEqual(result_docs, expected_docs)

    def test_filter_by_no_decis(self):
        """Test filtering by No_decis."""
        filters = {"filter-union-0": {"No_decis": ["ATA/1189/2022"]}}
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc2.id]
        self.assertEqual(result_docs, expected_docs)

    def test_filter_by_result(self):
        """Test filtering by Result."""
        filters = {"filter-union-0": {"Result": ["REJETE"]}}
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc2.id]
        self.assertEqual(result_docs, expected_docs)

    def test_filter_by_year(self):
        """Test filtering by Decision Year."""
        filters = {"filter-union-0": {"year_range": ["2020"]}}
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc1.id]
        self.assertEqual(result_docs, expected_docs)

    def test_combination_topic_and_year(self):
        """Test combining Topic and year_range filters."""
        filters = {
            "filter-union-0": {
                "Topic": ["résiliation"],
                "year_range": ["2022"],
            }
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc2.id]
        self.assertEqual(result_docs, expected_docs)

    def test_combination_norm_and_descriptor(self):
        """Test combining Norm and Descriptor filters."""
        filters = {
            "filter-union-0": {
                "Norm": ["LPA.46"],
                "descriptors": ["CALCUL DU DÉLAI"],
            }
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc3.id]
        self.assertEqual(result_docs, expected_docs)

    def test_combination_add_and_exclude(self):
        """Test combined adding and excluding filters."""
        filters = {
            "filter-union-0": {"year_range": ["2020"], "Norm": ["LPAC.20"]},
            "filter-exclude-0": {"descriptors": ["JUSTE MOTIF"]},
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = []
        self.assertEqual(result_docs, expected_docs)

    def test_exclude_by_norm_and_no_decis(self):
        """Test excluding by Norm and No_decis."""
        filters = {
            "filter-exclude-0": {
                "Norm": ["LPA.46"],
                "No_decis": ["ATA/220/2012"],
            },
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [
            self.doc1.id,
            self.doc2.id,
            self.doc4.id,
        ]
        self.assertEqual(sorted(result_docs), sorted(expected_docs))

    def test_add_and_exclude_multiple_conditions(self):
        filters = {
            "filter-union-0": {"descriptors": ["POLICE"]},
            "filter-union-1": {"Result": ["PARTIELMNT ADMIS"]},
            "filter-union-2": {"No_decis": ["ATA/220/2012"]},
            "filter-union-3": {"Norm": ["RPAC.46A"]},
            "filter-exclude": {
                "descriptors": ["PRINCIPE DE LA BONNE FOI"],
                "No_decis": ["ATA/1261/2018"],
            },
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [
            self.doc1.id,
            self.doc2.id,
        ]
        self.assertSetEqual(set(result_docs), set(expected_docs))

    def test_combination_all_fields(self):
        """Test combining all fields in union and exclude filters."""
        filters = {
            "filter-union-0": {"Topic": ["notification"]},
            "filter-exclude-0": {
                "descriptors": ["PRINCIPE DE LA BONNE FOI"],
                "No_decis": ["ATA/1261/2018"],
                "Result": ["PARTIELMNT ADMIS"],
                "Norm": ["RPAC.46A"],
                "year_range": ["2020"],
            },
        }
        result_docs = get_filtered_document(self.project, filters)
        expected_docs = [self.doc2.id]
        self.assertEqual(result_docs, expected_docs)

    def test_a_criterion_nothing_meets_keeps_nothing(self):
        filters = {
            "filter-union-0": {"Topic": ["administratif"], "Result": ["ADMIS"]}
        }
        self.assertEqual(get_filtered_document(self.project, filters), [])

    def test_a_keyword_is_searched_in_the_text_of_the_decisions(self):
        Document.objects.filter(pk=self.doc2.pk).update(
            raw_document_text="Le bailleur a donné le Congé (art. 271)."
        )
        for keyword in ("congé", "(art. 271)"):
            filters = {"filter-union-0": {"Keyword": [keyword]}}
            self.assertEqual(
                get_filtered_document(self.project, filters), [self.doc2.id]
            )

    def test_values_are_texts_not_patterns(self):
        Document.objects.filter(pk=self.doc3.pk).update(
            descriptors="FARDEAU DE LA PREUVE(EN GÉNÉRAL)",
            standards="CO.271(a);CO.257",
        )
        for criterion, value in (
            ("descriptors", "FARDEAU DE LA PREUVE(EN GÉNÉRAL)"),
            ("Norm", "CO.271(a)"),
            ("Norm", "CO.271(a"),
        ):
            filters = {"filter-union-0": {criterion: [value]}}
            self.assertEqual(
                get_filtered_document(self.project, filters), [self.doc3.id]
            )

    def test_a_finished_project_without_themes_keeps_its_decisions(self):
        Project.objects.filter(pk=self.project.pk).update(is_finish=True)
        self.project.refresh_from_db()
        ClusterElement.objects.filter(document=self.doc4).delete()
        # On the map: the decision a former clustering left off is out.
        self.assertEqual(len(get_filtered_document(self.project, {})), 3)

        Cluster.objects.all().delete()
        self.assertEqual(len(get_filtered_document(self.project, {})), 4)
        filters = {"filter-union-0": {"Result": ["REJETE"]}}
        self.assertEqual(
            get_filtered_document(self.project, filters), [self.doc2.id]
        )


class ValidateFiltersTests(SimpleTestCase):
    def test_years_are_read_as_typed(self):
        for typed, years in (
            (" 2020 ", "2020"),
            ("2019 - 2021", "2019-2021"),
            ("2019\u20132021", "2019-2021"),
        ):
            self.assertEqual(
                validate_filters({"filter-union-0": {"year_range": [typed]}}),
                {"filter-union-0": {"year_range": [years]}},
            )

    def test_what_is_not_a_filter_is_refused(self):
        for raw in (
            [],
            {"other": {}},
            {"filter-union-0": ["bail"]},
            {"filter-union-0": {"Norm": "CO"}},
            {"filter-union-0": {"Unknown": ["CO"]}},
            {"filter-union-0": {"year_range": ["mai 2020"]}},
            {"filter-union-0": {"year_range": ["2019-2020-2021"]}},
            {"filter-union-0": {"year_range": ["2022-2017"]}},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_filters(raw)

    def test_empty_values_and_groups_are_dropped(self):
        self.assertEqual(
            validate_filters(
                {
                    "filter-union-0": {"Norm": [" ", "CO.1\x00"], "Topic": []},
                    "filter-union-1": {},
                }
            ),
            {"filter-union-0": {"Norm": ["CO.1"]}},
        )


@override_settings(CLUSTERING_MIN_DOCUMENTS=CLUSTERING_MIN_DOCUMENTS_TEST)
class UndatedRefinementTests(TransactionTestCase):
    """A year refinement agrees with the search's date filter: decisions
    without a date (``decision_date`` null) stay in; excluding a range does
    not drop them either."""

    def setUp(self):
        self.project = Project.objects.create(name="undated decisions")
        cluster = Cluster.objects.create(project=self.project, topic="t")
        self.dated_2020 = Document.objects.create(
            project=self.project, decision_date="2020-10-27"
        )
        self.dated_2012 = Document.objects.create(
            project=self.project, decision_date="2012-04-17"
        )
        self.undated = Document.objects.create(
            project=self.project, decision_date=None
        )
        for position, document in enumerate(
            (self.dated_2020, self.dated_2012, self.undated)
        ):
            ClusterElement.objects.create(
                pos_x=position,
                pos_y=position,
                document=document,
                cluster=cluster,
            )

    def _filtered(self, filters):
        return set(get_filtered_document(self.project, filters))

    def test_year_filter_keeps_undated_documents(self):
        filters = {"filter-union-0": {"year_range": ["2020"]}}
        self.assertEqual(
            self._filtered(filters), {self.dated_2020.id, self.undated.id}
        )

    def test_year_range_filter_keeps_undated_documents(self):
        filters = {"filter-union-0": {"year_range": ["2010-2015"]}}
        self.assertEqual(
            self._filtered(filters), {self.dated_2012.id, self.undated.id}
        )

    def test_excluding_a_year_keeps_undated_documents(self):
        filters = {"filter-exclude-0": {"year_range": ["2020"]}}
        self.assertEqual(
            self._filtered(filters), {self.dated_2012.id, self.undated.id}
        )

    def test_undated_documents_still_need_the_other_criteria(self):
        Document.objects.filter(pk=self.dated_2020.pk).update(result="ADMIS")
        Document.objects.filter(pk=self.undated.pk).update(result="REJETE")
        filters = {
            "filter-union-0": {"year_range": ["2020"], "Result": ["ADMIS"]}
        }
        self.assertEqual(self._filtered(filters), {self.dated_2020.id})
