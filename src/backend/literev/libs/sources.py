"""Registry of the case-law sources the app can search.

Each source is one Elasticsearch index whose name is the source ``key``. The
registry is the single place that says what a source is called, which level of
the court system it belongs to and which canton it covers, so the search form,
the research assistant and the importers agree on one list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SourceLevel = Literal["federal", "cantonal", "international"]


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
        ``international``.
    canton
        Two-letter canton code for cantonal sources, ``CH`` for federal ones
        and an empty string for international courts.
    section_rag
        Whether the source is eligible for the section-based RAG pipeline.
        Sources without section embeddings fall back to the generic pipeline
        (see ``literev.libs.chroma_utils.has_section_collection``).
    """

    key: str
    label: str
    level: SourceLevel
    canton: str
    section_rag: bool = True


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
    # Cantonal courts, keyed by the lower-cased entscheidsuche `hierarchy[1]`
    # code and imported the same way. See `entscheidsuche.CANTONAL_SPIDERS`
    # for the spider -> source-key mapping.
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
    # European Court of Human Rights (and former Commission) decisions from
    # HUDOC, in French and English, populated via `manage.py import_echr`.
    SourceInfo(
        "echr",
        "Cour européenne des droits de l'homme (CourEDH)",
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
