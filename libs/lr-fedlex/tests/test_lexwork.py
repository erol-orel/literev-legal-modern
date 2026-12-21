"""The acts of the cantons publishing on LexWork, and their statute store.

The fixtures are real answers trimmed to a few articles: Bern's act on the
organisation of the courts (161.1, German and French) and Aargau's
ordinance on the direct federal tax (621.111, German, ``§`` articles),
each with one repealed article.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any, Callable

import pytest
import requests

from lr_contracts import StatutePort
from lr_fedlex import (
    LEXWORK_HOSTS,
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalNotFound,
    CantonalParseError,
    CantonalSourceError,
    CantonalStatuteStore,
    CombinedStatuteStore,
    ElasticsearchStatuteStore,
    GenevaStatuteStore,
    LexWorkSource,
    cantonal_act_kind,
    cantonal_designation,
    cantonal_sr,
    import_cantonal_act,
    parse_lexwork_act,
    parse_lexwork_index,
    split_cantonal_sr,
)

FIXTURES = Path(__file__).parent / "fixtures"


def payload(name: str) -> Any:
    return json.loads((FIXTURES / f"lexwork_{name}.json").read_text("utf-8"))


class _Response:
    def __init__(self, status: int, body: Any = None) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _Session:
    """Answers each URL from ``answers``, in order when given a list."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.urls: list[str] = []
        self.headers: list[dict[str, str]] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        self.headers.append(headers)
        answer = self.answers[url]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(answers: dict[str, Any]) -> tuple[LexWorkSource, _Session]:
    session = _Session(answers)
    return (
        LexWorkSource(
            CantonalClient(
                LEXWORK_HOSTS.values(),
                session=session,  # type: ignore[arg-type]
                delay=0,
                backoff=0,
                sleep=lambda _: None,
            )
        ),
        session,
    )


def entry(number: str) -> CantonalListing:
    return CantonalListing(number=number, title="")


BE_ACT_URL = (
    "https://www.belex.sites.be.ch/api/de/texts_of_law/161.1/show_as_json"
)
BE_INDEX_URL = (
    "https://www.belex.sites.be.ch/api/de/texts_of_law/lightweight_index"
    "?show_abrogated=false"
)


def test_the_listing_keeps_the_acts_in_force_and_says_which_have_a_text() -> (
    None
):
    acts = parse_lexwork_index(payload("be_index"))
    numbers = [act.number for act in acts]
    assert numbers == ["101.1", "155.21", "161.1", "211.1", "998.1"]
    # The abrogated act is left out; the PDF-only one has no text to read.
    assert [act.number for act in acts if not act.structured] == ["998.1"]
    assert acts[0].title == "Verfassung des Kantons Bern (KV)"
    with pytest.raises(CantonalParseError):
        parse_lexwork_index([1, 2])


def test_a_bilingual_act_is_read_in_each_of_its_languages() -> None:
    parsed = parse_lexwork_act(payload("be_161_1"), "BE")
    act = parsed.act
    assert act.sr == "BE 161.1"
    assert act.languages == ("de", "fr")
    assert act.abbreviation("fr") == "LOJM"
    assert act.abbreviation("de") == "GSOG"
    assert act.title("fr").startswith("Loi sur l'organisation des autorités")
    assert act.all_abbreviations == ("GSOG", "LOJM", "GSOG/BE", "LOJM/BE")
    assert act.kind == "act"
    assert act.url("fr") == (
        "https://www.belex.sites.be.ch/app/fr/texts_of_law/161.1"
    )
    # « in Kraft seit: 01.05.2026 bis: 31.12.2026 »
    assert (parsed.version_date, parsed.valid_until) == (
        "2026-05-01",
        "2026-12-31",
    )
    # Art. 42 is « … »: repealed, left out in both languages.
    assert parsed.repealed == ("42",)
    by_lang = dict(parsed.articles)
    assert [a.article for a in by_lang["fr"]] == [
        a.article for a in by_lang["de"]
    ]
    article = by_lang["fr"][1]
    assert (article.article, article.heading) == ("2", "Autorités judiciaires")
    assert article.section_path == ("1 Dispositions générales",)
    first = article.paragraphs[0]
    assert first.number == "1"
    assert (
        first.text == "Les autorités judiciaires du canton se subdivisent en"
    )
    assert first.letters[0] == ("a", "tribunaux suprêmes,")
    # A designation with a letter, the change mark (*) removed.
    assert "3a" in [a.article for a in by_lang["de"]]


def test_paragraph_signs_and_hidden_characters_are_read() -> None:
    parsed = parse_lexwork_act(payload("ag_621_111"), "AG")
    articles = dict(parsed.articles)["de"]
    assert [a.article for a in articles] == ["1", "2", "3"]
    assert articles[0].section_path == ("1. Behörden",)
    assert articles[1].paragraphs[0].letters[1] == (
        "b",
        "den Steuerkommissionen der Gemeinden;",
    )
    # A zero-width space opens a paragraph of § 3 on the site.
    assert all(
        "​" not in paragraph.text
        for article in articles
        for paragraph in article.paragraphs
    )
    assert parsed.act.kind == "ordinance"
    assert parsed.act.abbreviations == (("de", ""),)
    assert parsed.act.all_abbreviations == ()


def test_a_short_title_before_the_abbreviation_is_left_out() -> None:
    # Lucerne writes « Justizgesetz, JusG » where the others write « JusG ».
    answer = payload("ag_621_111")
    answer["text_of_law"]["abbreviation"] = "Justizgesetz, JusG"
    parsed = parse_lexwork_act(answer, "LU")
    assert parsed.act.abbreviations == (("de", "JusG"),)


def test_an_act_without_a_structured_text_is_no_article() -> None:
    answer = payload("ag_621_111")
    answer["text_of_law"]["selected_version"]["json_content"] = None
    with pytest.raises(CantonalNoArticle):
        parse_lexwork_act(answer, "AG")
    with pytest.raises(CantonalParseError):
        parse_lexwork_act({"error": "nope"}, "AG")


@pytest.mark.parametrize(
    ("designation", "expected"),
    [
        ("BE 161.1", ("BE", "161.1", "")),
        ("161.1/BE", ("BE", "161.1", "")),
        ("GSOG/BE", ("BE", "", "GSOG")),
        ("LOJM BE", ("BE", "", "LOJM")),
        ("VRPG (BE)", ("BE", "", "VRPG")),
        ("EG ZGB/AG", ("AG", "", "EG ZGB")),
        ("LPA/GE", None),
        ("LPers/VD", ("VD", "", "LPers")),
        ("LaCC/GE", None),
        ("CPP", None),
        ("", None),
    ],
)
def test_a_designation_names_a_lexwork_canton_s_act(
    designation: str, expected: tuple[str, str, str] | None
) -> None:
    assert cantonal_designation(designation) == expected


def test_the_sr_of_a_cantonal_act_names_its_canton() -> None:
    assert cantonal_sr("be", " 161.1 ") == "BE 161.1"
    assert split_cantonal_sr("GL IV G/1/7") == ("GL", "IV G/1/7")
    assert split_cantonal_sr("312.0") is None
    assert split_cantonal_sr("GE E 4 10") is None


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Verfassung des Kantons Bern", "core"),
        ("Constitution du canton de Fribourg", "core"),
        ("Gesetz über die Verwaltungsrechtspflege", "act"),
        ("Einführungsgesetz zum Zivilgesetzbuch", "act"),
        ("Steuergesetz", "act"),
        ("Loi sur l'organisation des tribunaux", "act"),
        ("Verordnung über die Gebühren", "ordinance"),
        ("Règlement d'exécution", "ordinance"),
        ("Konkordat über die Polizei", "other"),
    ],
)
def test_the_kind_of_an_act_is_read_from_its_title(
    title: str, kind: str
) -> None:
    assert cantonal_act_kind(title) == kind


def test_the_import_builds_one_document_per_article_and_language() -> None:
    lexwork, session = client(
        {BE_ACT_URL: _Response(200, payload("be_161_1"))}
    )
    result = import_cantonal_act(lexwork, "BE", entry("161.1"))
    documents = dict(result.documents)
    assert set(documents) == {"de", "fr"}
    document = documents["fr"][1]
    assert document["sr"] == "BE 161.1"
    assert document["lang"] == "fr"
    assert document["act_abbr"] == "LOJM"
    assert document["article"] == "2"
    assert document["valid_until"] == "2026-12-31"
    assert document["version_articles"] == len(documents["fr"])
    assert document["text"].startswith(
        "1 Les autorités judiciaires du canton se subdivisent en a. "
    )
    assert session.headers[0]["User-Agent"].startswith("literev-statutes")


def test_the_import_refuses_another_act_s_answer() -> None:
    url = BE_ACT_URL.replace("161.1", "161.2")
    lexwork, _ = client({url: _Response(200, payload("be_161_1"))})
    with pytest.raises(CantonalParseError, match=r"161\.1"):
        import_cantonal_act(lexwork, "BE", entry("161.2"))


def test_the_client_retries_lists_and_refuses_other_hosts() -> None:
    lexwork, session = client(
        {
            BE_INDEX_URL: [
                requests.ConnectionError("reset"),
                _Response(503),
                _Response(200, payload("be_index")),
            ]
        }
    )
    assert len(lexwork.fetch_index("BE")) == 5
    assert len(session.urls) == 3
    with pytest.raises(CantonalSourceError, match="not a cantonal"):
        lexwork.client.get_json("https://example.org/api")
    missing, _ = client({BE_ACT_URL: _Response(404)})
    with pytest.raises(CantonalNotFound):
        missing.fetch_act("BE", entry("161.1"))
    broken, _ = client({BE_ACT_URL: _Response(200, ValueError("html"))})
    with pytest.raises(CantonalParseError):
        broken.fetch_act("BE", entry("161.1"))


def test_a_number_with_slashes_is_sent_encoded() -> None:
    url = (
        "https://gesetze.gl.ch/api/de/texts_of_law/IV%20G%2F1%2F7/show_as_json"
    )
    lexwork, session = client({url: _Response(404)})
    with pytest.raises(CantonalNotFound):
        lexwork.fetch_act("GL", entry("IV G/1/7"))
    assert session.urls == [url]
    assert set(LEXWORK_HOSTS) >= {"BE", "FR", "VS", "AG", "GL"}


@pytest.fixture(scope="module")
def cantonal_documents() -> list[dict[str, Any]]:
    lexwork, _ = client(
        {
            BE_ACT_URL: _Response(200, payload("be_161_1")),
            "https://gesetzessammlungen.ag.ch/api/de/texts_of_law/621.111/"
            "show_as_json": _Response(200, payload("ag_621_111")),
        }
    )
    documents: list[dict[str, Any]] = []
    for canton, number in (("BE", "161.1"), ("AG", "621.111")):
        result = import_cantonal_act(lexwork, canton, entry(number))
        for _, docs in result.documents:
            documents.extend(docs)
    return documents


@pytest.fixture
def cantonal(
    make_es: Callable[..., Any], cantonal_documents: list[dict[str, Any]]
) -> CantonalStatuteStore:
    return CantonalStatuteStore(make_es(cantonal_documents))


def test_the_cantonal_store_implements_the_statute_port(
    cantonal: CantonalStatuteStore,
) -> None:
    assert isinstance(cantonal, StatutePort)


@pytest.mark.parametrize(
    ("act", "lang", "expected"),
    [
        ("BE 161.1", "fr", ("LOJM", "fr")),
        ("BE 161.1", "de", ("GSOG", "de")),
        ("161.1/BE", "it", ("LOJM", "fr")),
        ("LOJM/BE", "fr", ("LOJM", "fr")),
        ("GSOG BE", "de", ("GSOG", "de")),
        ("GSOG/BE", "fr", ("LOJM", "fr")),
    ],
)
def test_a_cantonal_article_is_read_by_number_or_abbreviation(
    cantonal: CantonalStatuteStore,
    act: str,
    lang: str,
    expected: tuple[str, str],
) -> None:
    article = cantonal.get(act, "art. 2", lang=lang)
    assert article is not None
    assert (article.act_abbr, article.lang) == expected
    assert (article.sr, article.article, article.canton) == (
        "BE 161.1",
        "2",
        "BE",
    )


def test_a_cantonal_get_refuses_other_cantons_and_missing_articles(
    cantonal: CantonalStatuteStore,
) -> None:
    assert cantonal.get("GSOG/AG", "2", lang="de") is None
    assert cantonal.get("GSOG/BE", "42", lang="de") is None
    assert cantonal.get("GSOG", "2", lang="de") is None
    assert cantonal.get("AG 621.111", "§ 2", lang="fr") is not None


def test_a_cantonal_search_stays_in_its_canton_and_falls_back_on_language(
    cantonal: CantonalStatuteStore,
) -> None:
    french = cantonal.search("autorités judiciaires", lang="fr", canton="be")
    assert french and all(
        (article.canton, article.lang) == ("BE", "fr") for article in french
    )
    # Aargau publishes in German only: a French query reads its German law.
    german = cantonal.search("Steueramt", lang="fr", canton="AG")
    assert german and all(
        (article.canton, article.lang) == ("AG", "de") for article in german
    )
    assert cantonal.search("Steueramt", lang="de", canton="BE") == []
    assert cantonal.search("Steueramt", lang="de", canton="ZH") == []


def test_the_combined_store_routes_and_adds_the_forum_s_law(
    make_es: Callable[..., Any],
    statute_documents: list[dict[str, Any]],
    cantonal: CantonalStatuteStore,
) -> None:
    combined = CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents)),
        GenevaStatuteStore(make_es([])),
        cantonal,
    )
    local = combined.get("LOJM/BE", "2", lang="fr")
    assert local is not None and local.canton == "BE"
    assert combined.get("BE 161.1", "2", lang="fr") == local
    federal = combined.get("CPP", "429", lang="fr")
    assert federal is not None and federal.canton == ""
    alone = combined.search("indemnité", lang="fr", size=4)
    mixed = combined.search("indemnité", lang="fr", size=4, canton="BE")
    assert mixed == alone  # no Bern article speaks of « indemnité »
    courts = combined.search("autorités", lang="fr", size=4, canton="BE")
    assert courts and courts[-1].canton == "BE"
    without = CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents))
    )
    assert without.get("LOJM/BE", "2", lang="fr") is None


def test_a_failing_cantonal_index_leaves_the_federal_results(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    store = CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents)),
        cantonal=CantonalStatuteStore(make_es(missing=True)),
    )
    results = store.search("indemnité", lang="fr", size=3, canton="BE")
    assert results and all(article.canton == "" for article in results)
