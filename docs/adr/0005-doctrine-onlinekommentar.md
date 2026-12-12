# ADR 0005 — Legal doctrine from Onlinekommentar.ch, by margin paragraph

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** LiteRev maintainers
- **Supersedes:** —

## Context

Lawyers argue from statutes, case law and doctrine. The app had the first two
(Fedlex, the courts, the ECtHR) and no doctrine: the commentaries Swiss lawyers
cite (« BSK StPO-Wehrenberg/Frank, Art. 429 N. 12 ») are sold by publishers
under licences that forbid reuse in another product.

Onlinekommentar.ch publishes open-access commentaries on Swiss federal law,
article by article, by named authors and editors, under CC BY 4.0, with a public
JSON API, margin-numbered paragraphs and a suggested citation per commentary.
About 400 commentaries cover the Constitution, the Code of Obligations, the
Civil Code, the Criminal and Civil Procedure Codes, the Data Protection Act, the
Anti-Money Laundering Act, the Federal Act on Political Rights, mutual
assistance in criminal matters and more; each is available in German, French,
Italian and English, three of the four being the platform's machine
translations.

## Decision

1. **Onlinekommentar.ch is the doctrine source.** Its licence (CC BY 4.0) allows
   any use, commercial included, with attribution; no other open commentary of
   Swiss law of that breadth exists.
2. **One Elasticsearch document per margin paragraph and language version**
   (`commentary_paragraphs`, an alias over versioned indexes swapped atomically,
   like the case-law and statute indexes). A margin paragraph is the unit
   lawyers cite (« N. 12 »), quote and verify; a whole commentary is too long to
   give a model or to match a question.
3. **Every language version is indexed, the original is cited.** Search runs on
   the version in the reader's language (its own analyzer); what is shown as a
   quote and cited is the original's paragraph of the same number, with its own
   suggested citation. A translation is shown only when no original is indexed,
   marked as a machine translation.
4. **SR numbers from the statute catalogue, not from the API's act.** The
   official abbreviations of the work's titles are looked up in the `lr_fedlex`
   catalogue, by majority, so « art. 429 CPP » finds « Art. 429 StPO » and a
   commentary the API files under another act is still found.
5. **Attribution travels with the text.** Every document carries the authors,
   editors, suggested citations, link, licence and whether it is a translation;
   every view that shows commentary text shows them.
6. **A framework-free library** (`libs/lr-commentary`) holds the client, parser,
   mapping and store; Django only wires settings, the command and the API.

## Alternatives rejected

- **Commercial commentaries** (Basler Kommentar, Commentaire romand): their
  licences forbid reuse in another product, and there is no API.
- **Whole commentaries as one document**: no pinpoint (N.) to cite or verify,
  and too long to rank against a question or to give the writer.
- **Only the original language**: a French question would not find a German
  commentary by BM25; the machine translations make it findable, while the
  original stays what is cited.
- **The API's `legislative_act`**: English titles only, sometimes missing, and a
  few commentaries filed under the wrong act.
- **Scraping the HTML pages**: the API returns the same content structured;
  pages are read only for the original language when no version has footnotes.

## Consequences

- A weekly import keeps the index current at a few dozen requests; a monthly run
  fetches everything again (about 45 minutes at one request every 1.5 s).
- Acts the statute catalogue does not hold (the Lugano Convention, the
  Cybercrime Convention) are indexed without an SR number, listed by the import,
  and not reachable from an article.
- The research engine can cite doctrine with its own marker kind (`[D#]`),
  designed in docs/legal-research.md; its quotes and margin numbers are checked
  against the indexed paragraphs like decision quotes.
