"""The acts of Vaud, read from the BLV (prestations.vd.ch).

The fixtures are real answers, trimmed: the list of volumes, two volumes
holding a few acts (one act filed in both), the versions of the Code de
droit privé judiciaire vaudois (CDPJ, 211.02) and three texts trimmed to a
few articles: the CDPJ (titles, chapters, sections, enumerations, footnote
markers, a heading with a subheading, an article and points repealed), the
Constitution (an image, a ``52a``, a repealed article, an alinéa ``3bis``)
and a regulation with lettered points (451.16.1).
"""

from __future__ import annotations

import json
import socket

from pathlib import Path
from typing import Any

import pytest

from lr_fedlex.blv import (
    BLV_HOST,
    BlvSource,
    blv_current_version,
    blv_page,
    blv_volumes,
    parse_blv_act,
    parse_blv_listing,
)
from lr_fedlex.cantonal import (
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    import_cantonal_act,
)

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://prestations.vd.ch/pub/blv-publication/"
CDPJ_KEY = "ad4e8c23-b444-4fb7-82a3-3149dc38ed0e"  # gitleaks:allow (an act identifier)
CDPJ_HTML_ID = "c3e2bc39-6210-498d-a11d-6757ac8a5f91"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any connection attempt fails the test."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a BLV test tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def payload(name: str) -> Any:
    return json.loads((FIXTURES / f"blv_{name}.json").read_text("utf-8"))


def page(name: str) -> str:
    return (FIXTURES / f"blv_{name}_html.txt").read_text("utf-8")


def cdpj() -> Any:
    return parse_blv_act(
        page("cdpj"),
        number="211.02",
        key=CDPJ_KEY,
        title_hint="Code du 12.01.2010 de droit privé judiciaire vaudois",
        version_date="2024-03-01",
    )


class _Response:
    def __init__(self, status: int, body: Any = None) -> None:
        self.status_code = status
        self._body = body
        self.encoding = "UTF-8"

    @property
    def content(self) -> bytes:
        return str(self._body).encode("utf-8")

    def json(self) -> Any:
        return self._body


class _Session:
    """Answers each URL from ``answers``."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        return self.answers[url]


def source(answers: dict[str, Any]) -> tuple[BlvSource, _Session]:
    session = _Session(answers)
    client = CantonalClient(
        [BLV_HOST],
        session=session,  # type: ignore[arg-type]
        delay=0,
        backoff=0,
        sleep=lambda _: None,
    )
    return BlvSource(client), session


def test_the_listing_gathers_the_acts_of_every_volume_once() -> None:
    assert blv_volumes(payload("volumes")) == tuple(
        str(code) for code in range(1, 10)
    )
    acts = parse_blv_listing([payload("volume_2"), payload("volume_5")])
    assert [act.number for act in acts] == [
        "142.52",
        "211.01.4",
        "211.02",
        "211.51",
        "211.51.1.2",
    ]
    by_number = {act.number: act for act in acts}
    cdpj_entry = by_number["211.02"]
    # « CODE du 12.01.2010 de droit privé judiciaire vaudois (CDPJ; BLV
    # 211.02) »: the kind in sentence case, the abbreviation and number out.
    assert cdpj_entry == CantonalListing(
        number="211.02",
        title="Code du 12.01.2010 de droit privé judiciaire vaudois",
        structured=True,
        key=CDPJ_KEY,
    )
    # A title without an abbreviation: « (BLV 211.51.1.2) » only.
    assert by_number["211.51.1.2"].title.startswith("Arrêté du 01.06.2011")
    assert "BLV" not in by_number["211.51.1.2"].title
    with pytest.raises(CantonalParseError):
        parse_blv_listing([{"code": "1"}])
    with pytest.raises(CantonalParseError):
        blv_volumes({"code": "1"})


def test_the_version_in_force_gives_the_text_and_its_dates() -> None:
    versions = payload("cdpj_versions")
    assert blv_current_version(versions) == (CDPJ_HTML_ID, "2024-03-01", "")
    # A version followed by another is valid until the eve of the next one.
    versions[1]["versionType"] = "ACTUELLE"
    assert blv_current_version(versions[1:]) == (
        "44070a4a-823d-43a9-b75f-7dc2a27d95b8",
        "2024-02-01",
        "2024-02-29",
    )
    # An act not yet in force has no current version.
    with pytest.raises(CantonalNoArticle):
        blv_current_version([dict(versions[0], versionType="FUTURE")])
    with pytest.raises(CantonalParseError):
        blv_current_version({"error": "nope"})


def test_an_act_is_read_with_its_title_abbreviation_and_page() -> None:
    parsed = cdpj()
    act = parsed.act
    assert act.sr == "VD 211.02"
    assert act.languages == ("fr",)
    assert act.title("fr") == "Code de droit privé judiciaire vaudois"
    assert act.abbreviation("fr") == "CDPJ"
    assert act.all_abbreviations == ("CDPJ", "CDPJ/VD")
    assert act.kind == "act"
    assert act.url("fr") == (f"{BASE}actes/consolide/211.02?id={CDPJ_KEY}")
    assert (parsed.version_date, parsed.valid_until) == ("2024-03-01", "")


def test_articles_carry_their_structure_headings_and_paragraphs() -> None:
    parsed = cdpj()
    articles = dict(parsed.articles)["fr"]
    assert [article.article for article in articles] == [
        "1",
        "2",
        "3",
        "5",
        "6",
        "11",
    ]
    first = articles[0]
    assert first.heading == "Objet de la loi"
    assert first.section_path == ("Titre I Dispositions générales",)
    assert [paragraph.number for paragraph in first.paragraphs] == [
        "1",
        "2",
        "3",
    ]
    # The footnote markers [A] and [B] are gone, without a stray space.
    assert first.paragraphs[0].text == (
        "La présente loi désigne les autorités judiciaires et "
        "administratives cantonales d'application du Code civil suisse "
        "(CC), du Code des obligations (CO) et d'autres lois fédérales de "
        "droit privé."
    )
    assert articles[2].section_path == (
        "Titre II Applications du droit fédéral",
        "Chapitre I Autorités d'application du droit matériel fédéral",
        "Section I Principes",
    )
    # « Compétences spéciales » heads Art. 5 to 9; « a) Juge de paix » is
    # Art. 5's own heading.
    fifth = articles[3]
    assert fifth.heading == "a) Juge de paix"
    assert fifth.heading_full == "Compétences spéciales / a) Juge de paix"
    assert fifth.paragraphs[0].letters[0] == (
        "1",
        "dresser l'inventaire d'une succession grevée de substitution, "
        "statuer sur les sûretés à fournir et ordonner l'administration "
        "d'office (art. 490 CC) ;",
    )
    # The amendment note « [ 7 ] » and its history are not in the text.
    sixth = articles[4]
    assert sixth.heading == "b) Président du tribunal d'arrondissement"
    assert all(
        "Modif" not in paragraph.text and "[" not in paragraph.text
        for article in articles
        for paragraph in article.paragraphs
    )


def test_repealed_points_and_articles_are_left_out() -> None:
    parsed = cdpj()
    articles = {
        article.article: article for article in dict(parsed.articles)["fr"]
    }
    # Points 2 and 4 of Art. 11 are « ... ».
    assert [label for label, _ in articles["11"].paragraphs[0].letters] == [
        "1",
        "3",
    ]
    # Art. 29 has nothing left: « ... ».
    assert "29" not in articles
    assert parsed.repealed == ("29",)


def test_images_letters_and_numbered_alineas_are_read() -> None:
    parsed = parse_blv_act(page("cst"), number="101.01")
    articles = {
        article.article: article for article in dict(parsed.articles)["fr"]
    }
    assert parsed.act.abbreviation("fr") == "Cst-VD"
    assert parsed.act.kind == "core"
    assert parsed.act.url("fr") == f"{BASE}actes/consolide/101.01"
    assert list(articles) == ["2", "52a", "179"]
    assert parsed.repealed == ("135",)
    # The coat of arms' image and its file name are not text.
    assert ".jpg" not in articles["2"].paragraphs[0].text
    assert articles["2"].paragraphs[0].text.endswith("« Liberté et Patrie ».")
    assert articles["52a"].heading == ""
    numbers = [paragraph.number for paragraph in articles["179"].paragraphs]
    assert "3bis" in numbers and "7" not in numbers
    regulation = parse_blv_act(page("rlprpci"), number="451.16.1")
    fifth = dict(regulation.articles)["fr"][1]
    assert fifth.paragraphs[0].letters == (
        ("a", "Les propriétaires ;"),
        ("b", "Les bénéficiaires d'un usufruit ;"),
        ("c", "Les bénéficiaires d'un droit de superficie."),
    )
    assert regulation.act.kind == "ordinance"


def test_a_page_of_another_act_or_without_articles_is_refused() -> None:
    with pytest.raises(CantonalParseError):
        parse_blv_act(page("cdpj"), number="211.03")
    with pytest.raises(CantonalNoArticle):
        parse_blv_act(
            "<html><head><script>var a = 1;</script></head>"
            "<body><p>Texte en PDF.</p></body></html>",
            number="211.02",
            title_hint="Code",
        )


def test_the_source_lists_the_volumes_and_reads_the_version_in_force() -> None:
    volumes = payload("volumes")
    answers: dict[str, Any] = {
        f"{BASE}api/recueil-systematique": _Response(200, volumes),
        **{
            f"{BASE}api/recueil-systematique?code={code}": _Response(200, [])
            for code in range(1, 10)
        },
    }
    answers[f"{BASE}api/recueil-systematique?code=2"] = _Response(
        200, payload("volume_2")
    )
    answers[f"{BASE}api/recueil-systematique?code=5"] = _Response(
        200, payload("volume_5")
    )
    answers[f"{BASE}api/actes/CONSOLIDE?id={CDPJ_KEY}&cote=211.02"] = (
        _Response(200, payload("cdpj_versions"))
    )
    answers[f"{BASE}api/actes/{CDPJ_HTML_ID}/html"] = _Response(
        200, page("cdpj")
    )
    blv, session = source(answers)
    acts = blv.fetch_index("VD")
    assert len(acts) == 5
    assert len(session.urls) == 10
    entry = next(act for act in acts if act.number == "211.02")
    result = import_cantonal_act(blv, "VD", entry)
    assert result.act.sr == "VD 211.02"
    assert result.version_date == "2024-03-01"
    documents = dict(result.documents)["fr"]
    assert len(documents) == 6
    assert documents[0]["sr"] == "VD 211.02"
    assert documents[0]["act_abbrs"] == ["CDPJ", "CDPJ/VD"]
    assert documents[0]["url"] == f"{BASE}actes/consolide/211.02?id={CDPJ_KEY}"
    assert session.urls[-2:] == [
        f"{BASE}api/actes/CONSOLIDE?id={CDPJ_KEY}&cote=211.02",
        f"{BASE}api/actes/{CDPJ_HTML_ID}/html",
    ]
    with pytest.raises(ValueError):
        blv.fetch_index("NE")
    with pytest.raises(CantonalNoArticle):
        blv.fetch_act("VD", CantonalListing(number="211.02", title="Code"))


def test_the_page_address_has_the_act_id() -> None:
    assert blv_page("211.02", "") == f"{BASE}actes/consolide/211.02"
    assert blv_page("211.02", "a b") == (
        f"{BASE}actes/consolide/211.02?id=a+b"
    )
