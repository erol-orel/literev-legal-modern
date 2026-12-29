"""Registry of the case-law sources the app can search.

Each source is one Elasticsearch index whose name is the source ``key``. The
registry is the single place that says what a source is called, which level of
the court system it belongs to, which canton it covers and in which languages
its decisions are written, so the search form, the research assistant and the
importers agree on one list.

Not every source is a court. The ``administrative`` level holds the published
practice of governments and administrative authorities (the Federal Council,
the JAAC/VPB, the data protection commissioner, the competition commission,
cantonal governments and departments deciding appeals); the ``arbitration``
level holds private tribunals (the Swiss sports tribunals). Both are
practice levels (``lr_contracts.research.PRACTICE_LEVELS``): searched and
shown apart from the court decisions, never as case law.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from lr_contracts.research import CourtLevel
from lr_search.geneva_export import GENEVA_COLLECTIONS

# The levels of the court system (``lr_contracts.research.COURT_LEVELS``)
# and those of decisions no state court took (``PRACTICE_LEVELS``).
SourceLevel = CourtLevel

# Languages of Swiss decisions, in the order query terms are written.
DECISION_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
# Official languages of the cantons whose courts do not decide in German
# only (Romansh, in Graubünden, is not a language of the indexed decisions).
# Every other canton decides in German.
CANTON_LANGUAGES: dict[str, tuple[str, ...]] = {
    "GE": ("fr",),
    "VD": ("fr",),
    "NE": ("fr",),
    "JU": ("fr",),
    "FR": ("fr", "de"),
    "VS": ("fr", "de"),
    "BE": ("fr", "de"),
    "TI": ("it",),
    "GR": ("de", "it"),
}
GERMAN_ONLY: tuple[str, ...] = ("de",)


@dataclass(frozen=True, slots=True)
class SourceInfo:
    """One searchable case-law source (an Elasticsearch index).

    Parameters
    ----------
    key
        Elasticsearch index name, also the value stored on projects.
    label
        Human-readable court name shown in the UI.
    level
        Position in the court system: ``federal``, ``cantonal`` or
        ``international``; or, for a body that is not a court,
        ``administrative`` (governments and administrative authorities) or
        ``arbitration`` (private tribunals).
    canton
        Two-letter canton code for cantonal courts and authorities, ``CH``
        for federal ones and an empty string for international courts and
        private tribunals.
    section_rag
        Whether the source is eligible for the section-based RAG pipeline.
        Sources without a ``<source>_sections`` index fall back to the
        generic pipeline (see
        ``literev.libs.es_section_retrieval.has_section_index``).
    """

    key: str
    label: str
    level: SourceLevel
    canton: str
    section_rag: bool = True

    @property
    def languages(self) -> tuple[str, ...]:
        """Languages of the decisions the project pipeline reads, in
        :data:`DECISION_LANGUAGES` order.

        Federal courts and authorities and the Swiss sports tribunals
        decide in French, German and Italian; a cantonal court or authority
        in its canton's official languages; the ECtHR source in French (its
        English documents are not processed by projects).
        """
        if self.canton == "CH" or self.level == "arbitration":
            return DECISION_LANGUAGES
        if self.level == "international":
            return ("fr",)
        return CANTON_LANGUAGES.get(self.canton, GERMAN_ONLY)


SOURCES: tuple[SourceInfo, ...] = (
    SourceInfo(
        "chambre_administrative", "Chambre Administrative", "cantonal", "GE"
    ),
    SourceInfo("chambre_penale", "Chambre Penale", "cantonal", "GE"),
    SourceInfo("chambre_civile", "Chambre Civile", "cantonal", "GE"),
    # Swiss federal courts, populated via `manage.py import_entscheidsuche`.
    SourceInfo(
        "bundesgericht", "Tribunal fédéral (Bundesgericht)", "federal", "CH"
    ),
    SourceInfo(
        "atf", "Tribunal fédéral — arrêts principaux (ATF)", "federal", "CH"
    ),
    SourceInfo(
        "bundesverwaltungsgericht",
        "Tribunal administratif fédéral",
        "federal",
        "CH",
    ),
    SourceInfo(
        "bundesstrafgericht", "Tribunal pénal fédéral", "federal", "CH"
    ),
    SourceInfo(
        "bundespatentgericht", "Tribunal fédéral des brevets", "federal", "CH"
    ),
    SourceInfo(
        "atf_avant_1954",
        "Tribunal fédéral — arrêts principaux 1875-1953 (ATF)",
        "federal",
        "CH",
        section_rag=False,
    ),
    SourceInfo(
        "militaerkassationsgericht",
        "Tribunal militaire de cassation (Militärkassationsgericht)",
        "federal",
        "CH",
        section_rag=False,
    ),
    # Cantonal courts, keyed by the lower-cased entscheidsuche `hierarchy[1]`
    # code and imported the same way. Labels read "<canton> — <court>
    # (<original name>)". See `entscheidsuche.CANTONAL_COURTS` for the
    # court -> source-key mapping and `entscheidsuche.UNREGISTERED_CODES` for
    # the entscheidsuche bodies deliberately left out.
    SourceInfo("vd_tc", "Vaud — Tribunal cantonal", "cantonal", "VD"),
    SourceInfo("fr_tc", "Fribourg — Tribunal cantonal", "cantonal", "FR"),
    SourceInfo("ne_tc", "Neuchâtel — Tribunal cantonal", "cantonal", "NE"),
    SourceInfo("ju_tc", "Jura — Tribunal cantonal", "cantonal", "JU"),
    SourceInfo("vs_tc", "Valais — Tribunal cantonal", "cantonal", "VS"),
    SourceInfo("vs_bzg", "Valais — Tribunaux de district", "cantonal", "VS"),
    SourceInfo(
        "ge_tapi",
        "Genève — Tribunal administratif de première instance",
        "cantonal",
        "GE",
    ),
    SourceInfo("ge_tp", "Genève — Tribunal pénal", "cantonal", "GE"),
    SourceInfo("be_vg", "Berne — Tribunal administratif", "cantonal", "BE"),
    # Every other cantonal court published on entscheidsuche.ch, by canton.
    # They have no section embeddings yet, so they use the generic RAG
    # pipeline until `section_rag` is switched on for a source.
    *(
        SourceInfo(key, label, "cantonal", key[:2].upper(), section_rag=False)
        for key, label in (
            ("ag_og", "Argovie — Tribunal supérieur (Obergericht)"),
            (
                "ag_svwg",
                "Argovie — Tribunal administratif spécial "
                "(Spezialverwaltungsgericht)",
            ),
            ("ag_jg", "Argovie — Tribunal de la magistrature (Justizgericht)"),
            ("ag_ak", "Argovie — Commission des avocats (Anwaltskommission)"),
            (
                "ag_auk",
                "Argovie — Commission de surveillance (Aufsichtskommission)",
            ),
            (
                "ai_bzg",
                "Appenzell Rhodes-Intérieures — Tribunal de district "
                "(Bezirksgericht)",
            ),
            (
                "ar_og",
                "Appenzell Rhodes-Extérieures — Tribunal supérieur "
                "(Obergericht)",
            ),
            (
                "ar_kg",
                "Appenzell Rhodes-Extérieures — Tribunal cantonal "
                "(Kantonsgericht)",
            ),
            ("be_og", "Berne — Cour suprême (Obergericht)"),
            (
                "be_srk",
                "Berne — Commission des recours en matière fiscale "
                "(Steuerrekurskommission)",
            ),
            (
                "be_ak",
                "Berne — Autorité de surveillance des avocats "
                "(Anwaltsaufsichtsbehörde)",
            ),
            ("bl_kg", "Bâle-Campagne — Tribunal cantonal (Kantonsgericht)"),
            ("bl_sg", "Bâle-Campagne — Tribunal fiscal (Steuergericht)"),
            (
                "bl_eg",
                "Bâle-Campagne — Tribunal d'expropriation (Enteignungsgericht)",
            ),
            (
                "bl_zmg",
                "Bâle-Campagne — Tribunal des mesures de contrainte "
                "(Zwangsmassnahmengericht)",
            ),
            ("bs_apg", "Bâle-Ville — Cour d'appel (Appellationsgericht)"),
            (
                "bs_svg",
                "Bâle-Ville — Tribunal des assurances sociales "
                "(Sozialversicherungsgericht)",
            ),
            ("ge_capj", "Genève — Cour d'appel du pouvoir judiciaire"),
            (
                "ge_cj_014",
                "Genève — Cour de justice, Chambre des assurances sociales",
            ),
            (
                "ge_cj_015",
                "Genève — Cour de justice, Chambre constitutionnelle",
            ),
            ("gl_og", "Glaris — Tribunal supérieur (Obergericht)"),
            ("gl_vg", "Glaris — Tribunal administratif (Verwaltungsgericht)"),
            ("gl_kg", "Glaris — Tribunal cantonal (Kantonsgericht)"),
            ("gr_kg", "Grisons — Tribunal cantonal (Kantonsgericht)"),
            ("gr_vg", "Grisons — Tribunal administratif (Verwaltungsgericht)"),
            ("ju_tpi", "Jura — Tribunal de première instance"),
            ("lu_kg", "Lucerne — Tribunal cantonal (Kantonsgericht)"),
            ("lu_og", "Lucerne — Tribunal supérieur (Obergericht)"),
            (
                "lu_vwg",
                "Lucerne — Tribunal administratif (Verwaltungsgericht)",
            ),
            (
                "lu_bzg",
                "Lucerne — Tribunaux de première instance "
                "(Erstinstanzliche Gerichte)",
            ),
            (
                "lu_sa",
                "Lucerne — Tribunal arbitral des assurances sociales "
                "(Schiedsgericht Sozialversicherungsrecht)",
            ),
            (
                "lu_auk",
                "Lucerne — Autorités de surveillance et commissions "
                "(Aufsichtsbehörden und Kommissionen)",
            ),
            ("ne_tr", "Neuchâtel — Tribunaux régionaux"),
            (
                "ne_ara",
                "Neuchâtel — Autorité de recours des avocates, des avocats "
                "et du notariat",
            ),
            ("ne_asl", "Neuchâtel — Autorité de surveillance LP"),
            ("ne_ass", "Neuchâtel — Autorité supérieure de surveillance LP"),
            ("ne_ats", "Neuchâtel — Autorité tutélaire de surveillance"),
            ("ne_ca", "Neuchâtel — Autorité de surveillance des avocats"),
            ("ne_cn", "Neuchâtel — Autorité de surveillance du notariat"),
            ("nw_og", "Nidwald — Tribunaux (Gerichte)"),
            ("sg_kg", "Saint-Gall — Tribunal cantonal (Kantonsgericht)"),
            ("sg_hg", "Saint-Gall — Tribunal de commerce (Handelsgericht)"),
            (
                "sg_vg",
                "Saint-Gall — Tribunal administratif (Verwaltungsgericht)",
            ),
            (
                "sg_vsg",
                "Saint-Gall — Tribunal des assurances (Versicherungsgericht)",
            ),
            (
                "sg_vwek",
                "Saint-Gall — Commission de recours administrative "
                "(Verwaltungsrekurskommission)",
            ),
            (
                "sg_absk",
                "Saint-Gall — Autorité de surveillance en matière de "
                "poursuite et de faillite (Aufsichtsbehörde für "
                "Schuldbetreibung und Konkurs)",
            ),
            ("sh_og", "Schaffhouse — Tribunal supérieur (Obergericht)"),
            ("so_og", "Soleure — Tribunal supérieur (Obergericht)"),
            ("so_vg", "Soleure — Tribunal administratif (Verwaltungsgericht)"),
            (
                "so_vsg",
                "Soleure — Tribunal des assurances (Versicherungsgericht)",
            ),
            ("so_stg", "Soleure — Tribunal fiscal (Steuergericht)"),
            (
                "so_sk",
                "Soleure — Commission d'estimation (Schätzungskommission)",
            ),
            ("sz_kg", "Schwytz — Tribunal cantonal (Kantonsgericht)"),
            ("sz_vg", "Schwytz — Tribunal administratif (Verwaltungsgericht)"),
            ("tg_og", "Thurgovie — Tribunal supérieur (Obergericht)"),
            (
                "ti_trac",
                "Tessin — Tribunal d'appel, droit civil "
                "(Tribunale di appello, diritto civile)",
            ),
            (
                "ti_trap",
                "Tessin — Tribunal d'appel, droit pénal "
                "(Tribunale di appello, diritto penale)",
            ),
            (
                "ti_carp",
                "Tessin — Cour d'appel et de révision pénale "
                "(Corte di appello e di revisione penale)",
            ),
            (
                "ti_crp",
                "Tessin — Chambre des recours pénale "
                "(Camera dei ricorsi penali)",
            ),
            (
                "ti_tpc",
                "Tessin — Tribunal pénal cantonal "
                "(Tribunale penale cantonale)",
            ),
            (
                "ti_pp",
                "Tessin — Président de la Pretura penale "
                "(Presidente della Pretura penale)",
            ),
            (
                "ti_giar",
                "Tessin — Juge de l'instruction et de l'arrestation "
                "(Giudice dell'istruzione e dell'arresto)",
            ),
            (
                "ti_tca",
                "Tessin — Tribunal cantonal administratif "
                "(Tribunale cantonale amministrativo)",
            ),
            (
                "ti_tcas",
                "Tessin — Tribunal cantonal des assurances "
                "(Tribunale cantonale delle assicurazioni)",
            ),
            (
                "ti_cati",
                "Tessin — Chambre de droit fiscal "
                "(Camera di diritto tributario)",
            ),
            (
                "ti_te",
                "Tessin — Tribunal d'expropriation "
                "(Tribunale di espropriazione)",
            ),
            (
                "ti_trpi",
                "Tessin — Tribunal de la planification "
                "(Tribunale della pianificazione)",
            ),
            ("ur_og", "Uri — Tribunal supérieur (Obergericht)"),
            ("vd_tn", "Vaud — Tribunal neutre"),
            (
                "vs_srk",
                "Valais — Commission cantonale de recours en matière fiscale "
                "(Kantonale Steuerrekurskommission)",
            ),
            ("vs_ag", "Valais — Tribunal du travail (Arbeitsgericht)"),
            ("zg_og", "Zoug — Tribunal supérieur (Obergericht)"),
            ("zg_vg", "Zoug — Tribunal administratif (Verwaltungsgericht)"),
            ("zh_og", "Zurich — Tribunal supérieur (Obergericht)"),
            ("zh_vg", "Zurich — Tribunal administratif (Verwaltungsgericht)"),
            (
                "zh_svg",
                "Zurich — Tribunal des assurances sociales "
                "(Sozialversicherungsgericht)",
            ),
            ("zh_hg", "Zurich — Tribunal de commerce (Handelsgericht)"),
            ("zh_ksg", "Zurich — Tribunal de cassation (Kassationsgericht)"),
            ("zh_bk", "Zurich — Tribunaux de district (Bezirksgerichte)"),
            (
                "zh_srk",
                "Zurich — Tribunal des recours en matière fiscale "
                "(Steuerrekursgericht)",
            ),
            (
                "zh_brk",
                "Zurich — Tribunal des recours en matière de construction "
                "(Baurekursgericht)",
            ),
        )
    ),
    # Published practice of federal authorities that are not courts, imported
    # from entscheidsuche.ch (`entscheidsuche.ADMINISTRATIVE_BODIES`).
    *(
        SourceInfo(key, label, "administrative", "CH", section_rag=False)
        for key, label in (
            (
                "ch_br",
                "Confédération — Conseil fédéral, décisions sur recours "
                "(Bundesrat)",
            ),
            (
                "ch_vb",
                "Confédération — Jurisprudence des autorités administratives "
                "de la Confédération (JAAC/VPB)",
            ),
            (
                "ch_edoeb",
                "Confédération — Préposé fédéral à la protection des données "
                "et à la transparence (EDÖB)",
            ),
            ("ch_wbk", "Confédération — Commission de la concurrence (WEKO)"),
        )
    ),
    # Cantonal governments and departments deciding appeals or publishing
    # their practice, keyed like the cantonal courts.
    *(
        SourceInfo(
            key, label, "administrative", key[:2].upper(), section_rag=False
        )
        for key, label in (
            ("ag_rr", "Argovie — Conseil d'État (Regierungsrat)"),
            ("ag_vb", "Argovie — Départements (Verwaltungsbehörden)"),
            (
                "ag_bv",
                "Argovie — Département des constructions, des transports et "
                "de l'environnement (Departement Bau, Verkehr und Umwelt)",
            ),
            (
                "ag_bg",
                "Argovie — Recueil de décisions en droit de la construction "
                "(Entscheidsammlung Baugesetzgebung)",
            ),
            (
                "ag_gb",
                "Argovie — Registre foncier et notariat, décisions "
                "administratives et judiciaires (Entscheide Grundbuch und "
                "Notariat)",
            ),
            (
                "ar_vb",
                "Appenzell Rhodes-Extérieures — Conseil d'État et "
                "administration (Regierungsrat und Verwaltung)",
            ),
            (
                "be_vb",
                "Berne — Directions cantonales (Verwaltungsbehörden)",
            ),
            ("lu_rr", "Lucerne — Conseil d'État (Regierungsrat)"),
            (
                "lu_bkd",
                "Lucerne — Département de la formation et de la culture "
                "(Bildungs- und Kulturdepartement)",
            ),
            (
                "lu_gsd",
                "Lucerne — Département de la santé et des affaires sociales "
                "(Gesundheits- und Sozialdepartement)",
            ),
            (
                "lu_jsd",
                "Lucerne — Département de la justice et de la sécurité "
                "(Justiz- und Sicherheitsdepartement)",
            ),
            (
                "lu_avw",
                "Lucerne — Autres autorités administratives "
                "(andere Verwaltungsbehörden)",
            ),
            ("sg_dep", "Saint-Gall — Départements (Departemente)"),
        )
    ),
    # The Swiss sports tribunals: private bodies of Swiss Olympic, not state
    # courts (their awards go to the Court of Arbitration for Sport).
    SourceInfo(
        "ta_sst",
        "Arbitrage — Tribunal du sport suisse (Schweizer Sportgericht)",
        "arbitration",
        "",
        section_rag=False,
    ),
    SourceInfo(
        "ta_dzk",
        "Arbitrage — Chambre disciplinaire du sport suisse "
        "(Disziplinarkammer des Schweizer Sports)",
        "arbitration",
        "",
        section_rag=False,
    ),
    # European Court of Human Rights (and former Commission) decisions from
    # HUDOC, in French and English, populated via `manage.py import_echr
    # --scope leading`: every case against Switzerland and the Court's
    # leading case law against every State.
    SourceInfo(
        "echr",
        "Cour européenne des droits de l'homme (CourEDH) — affaires suisses "
        "et jurisprudence de principe",
        "international",
        "",
        section_rag=False,
    ),
)

SOURCES_BY_KEY: dict[str, SourceInfo] = {
    source.key: source for source in SOURCES
}


def source_info(key: str) -> SourceInfo | None:
    """Return the registry entry for ``key``, or ``None`` if unknown."""
    return SOURCES_BY_KEY.get(key)


def collection_source(collection: str) -> str:
    """The source holding the decisions of a collection.

    Parameters
    ----------
    collection
        A decision's ``collector_name`` (``Document.chamber``): in the three
        Geneva chambers, the court's collection (``acjc``, ``ata``); in
        every other source, the source key itself.

    Returns
    -------
    str
        The source key (``chambre_civile``), which the decision's page and
        the search results name it by.
    """
    return GENEVA_COLLECTIONS.get(collection.strip().lower(), collection)


def sources_languages(keys: Iterable[str]) -> tuple[str, ...]:
    """Languages of the decisions of the sources ``keys``.

    Parameters
    ----------
    keys
        Source keys; unknown keys are ignored.

    Returns
    -------
    tuple[str, ...]
        The union of the sources' :attr:`SourceInfo.languages`, in
        :data:`DECISION_LANGUAGES` order; empty when no key is known.
    """
    found = {
        language
        for info in (source_info(key) for key in keys)
        if info is not None
        for language in info.languages
    }
    return tuple(code for code in DECISION_LANGUAGES if code in found)
