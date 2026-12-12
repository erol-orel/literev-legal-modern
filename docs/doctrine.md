# Legal doctrine (Onlinekommentar.ch)

The open-access commentaries on Swiss federal law of
[Onlinekommentar.ch](https://onlinekommentar.ch), article by article, are the
app's doctrine source. They are imported from the platform's public JSON API
into the Elasticsearch index `commentary_paragraphs` (an alias), one document
per margin paragraph (« N. 12 ») and language version, mapped to the SR number
of the statute index, so that « art. 14 LIFD » finds its commentary.

- The statute article API and its React views (the article popover of the
  decision viewer, the article text opened from a memo's legal bases) list the
  commentaries on the article with their authors, suggested citation, link and
  licence ([Statute API](#statute-api-and-coverage)).
- The coverage page counts the commentaries indexed.
- The research engine's use of doctrine (`[D#]`) is designed in
  [legal-research.md](legal-research.md#doctrine-d) and not implemented yet.

The framework-free code is `libs/lr-commentary` (client, parser, mapping, index,
store); the Django side is `literev/libs/commentaries.py`,
`manage.py import_commentaries` and `makim django.import-commentaries`. See
[ADR 0005](adr/0005-doctrine-onlinekommentar.md) for the choice.

## Licence and attribution

Every commentary is published under the Creative Commons licence **Attribution
4.0 International (CC BY 4.0)**, which allows any use, commercial use included,
with attribution. What the platform says (read 12 December 2026):

- <https://onlinekommentar.ch/de/creative-commons-license>: « Die Kommentare auf
  dem Onlinekommentar werden unter einer Creative-Commons-Lizenz veröffentlicht.
  » … « Der Onlinekommentar benutzt die Lizenz CC-BY. Das bedeutet, dass der
  Text der Kommentierung verwendet werden kann, solange der Name des Urhebers
  oder der Urheberin genannt wird. » (linking
  <https://creativecommons.org/licenses/by/4.0/deed.de>); in French
  (<https://onlinekommentar.ch/fr/creative-commons-license>): « Le Commentaire
  en ligne utilise la licence CC-BY. Cela signifie que le texte du commentaire
  peut être utilisé tant que le nom de l’auteur(e) est mentionné. »
- <https://onlinekommentar.ch/de/herausgeberschaftsvereinbarung>, § 3.4: « Die
  Kommentierungen werden auf dem Onlinekommentar in einer Creative
  Commons-Lizenz veröffentlicht, zurzeit Namensnennung 4.0 International (CC BY
  4.0). »
- <https://onlinekommentar.ch/de/vorteile>: « Die Kommentierungen auf
  Onlinekommentar sind alle über die standardisierte Creative Commons-Lizenz
  CC-BY lizenziert. Danach können die Kommentierungen mit Namensnennung des
  Autors frei genutzt werden. » and « Urheberrecht verbleibt bei der/beim
  Kommentator:in »; the same page says « Ihre Kommentierung wird maschinell
  übersetzt ».
- The API has no terms of its own (no API, terms of use or AGB page exists);
  `robots.txt` disallows nothing. The platform is run by the non-profit Verein
  Onlinekommentar (Diamond Open Access).

CC BY 4.0 (§ 3(a)) asks, wherever the text is shown: the authors' names, the
title (suggested citation), a link to the material, the licence with its link,
and an indication of changes. The app therefore shows, with every commentary or
paragraph:

| Attribution part      | Where it comes from                                                                         |
| --------------------- | ------------------------------------------------------------------------------------------- |
| Authors (and editors) | `authors`, `editors` of the API                                                             |
| Title / citation      | `suggested_citation_short` with the margin number (`OK-Bentele/Hongler, Art. 14 DBG N. 12`) |
| Publisher and link    | « Onlinekommentar.ch », `url` (the commentary page, with the paragraph anchor `#p12`)       |
| Licence               | « CC BY 4.0 » linking <https://creativecommons.org/licenses/by/4.0/>                        |
| Changes               | extracts with footnotes left out; « machine translation » for a translated version          |

Every indexed paragraph carries these fields (`authors`, `editors`, `citation`,
`citation_long`, `url`, `licence`, `licence_url`, `translated`), so whatever
shows a paragraph can attribute it. The recorded test fixtures carry their
attribution in `libs/lr-commentary/tests/conftest.py`.

## The API

| Request                                    | Answer                                                                                                                                                                                                             |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /api/commentaries?language=de`        | The commentaries in that language, 50 per page, newest first (`links.next` until `null`, `meta.total`). `language` is `de`, `fr`, `it` or `en` (default `en`); other parameters (`per_page`, `limit`) are ignored. |
| `GET /api/commentaries/<id>`               | `{data: {...}}`: the list fields plus `suggested_citation_short` / `_long`, `legal_text` (the provision, HTML) and `content` (the commentary, HTML).                                                               |
| `GET /<lang>/kommentare/<slug>` (the page) | HTML whose embedded data says `original_language: 'de'`; the API does not.                                                                                                                                         |

The API answers with `x-ratelimit-limit: 60` (per minute). The client
(`lr_commentary.OnlineKommentarClient`) sends one request at a time, at least
1.5 s apart (40 a minute), retries connection errors, timeouts and 429/5xx with
exponential backoff and `Retry-After` (giving up beyond 10 minutes), and sends
the generic User-Agent `literev-legal commentary importer (lr-commentary)`, with
no personal data.

What the data looks like, and what the importer makes of it:

- **Four versions per commentary.** Every commentary is listed in German,
  French, Italian and English, four items with their own id, title
  (`Art. 14 DBG`, `Art. 14 LIFD`, `Art. 14 LIFD`, `Art. 14 FDTA`), sometimes
  their own date and page slug. One is the authors' text; the platform
  machine-translates it into the three others. `lr_commentary.works` gathers
  them into one work, keyed by the legislative act's id, what the title comments
  (kind, articles, the numbers and letters of the subdivision) and the author
  ids.
- **The original.** Machine translations carry no footnotes, so the only version
  with footnotes is the original; otherwise the language the served index knew,
  else the commentary page (`original_language`, one request). Of the 403 works,
  the pages say 317 were written in German, 67 in French, 17 in English, 2 in
  Italian.
- **Margin paragraphs.** The content is a flat run of headings (`h2`–`h5`) and
  paragraphs; a margin paragraph is
  `<p id="p12"><span class="paragraph-nr">12</span> …</p>`, the unnumbered
  paragraphs and lists after it belong to it, and the unnumbered paragraphs
  after a heading (bibliography, list of materials) are not commentary text. A
  few paragraphs have no id (10 in December 2026) and one commentary ends every
  id in a no-break space: the number span that opens a paragraph then gives its
  number (its link opens the page at the top). Footnotes
  (`<footnote data-content="…">`) are left out and counted. The margin numbers
  are the same in every language version.
- **Titles.** `lr_commentary.titles.parse_title` reads the kind (`article`,
  `preliminary` for « Vorb. zu Art. 376-378 StPO » / « Rem. sur art. … », the
  `introduction` of an act, `other`), the articles (ranges expanded: 376, 377,
  378), the subdivision (`Abs. 2 lit. a`) and the act abbreviation.
- **Acts.** The API files each commentary under a `legislative_act` (title in
  English only, sometimes missing, a few commentaries filed under another act).
  The importer ignores it for the SR number: `lr_commentary.acts.resolve_sr`
  looks the German, French and Italian abbreviations of the work's titles up in
  the `lr_fedlex` catalogue and keeps the SR number most of them name (the
  English abbreviations, `FDTA`, `CrimPC`, are the platform's own). An act the
  catalogue does not know stays unmapped, is indexed without `sr` and listed by
  the import.

## Index `commentary_paragraphs`

An alias over versioned indexes (`commentary_paragraphs-<timestamp>`,
`lr_search.aliases`), `settings.COMMENTARY_INDEX`. One document per margin
paragraph and language version, id `<version id>:<number>`; mapping
`lr_commentary.index.index_mapping` (strict, `_meta.lr_commentary_mapping`).

| Field                                | Type                           | Example                                                      |
| ------------------------------------ | ------------------------------ | ------------------------------------------------------------ |
| `source`                             | keyword                        | `onlinekommentar`                                            |
| `commentary_id`                      | keyword                        | the version's API id                                         |
| `work_key`                           | keyword                        | shared by the four versions                                  |
| `original_id`                        | keyword                        | id of the version in the original language                   |
| `original`                           | boolean                        | this version is the original                                 |
| `language` / `original_language`     | keyword                        | `fr` / `de`                                                  |
| `translated`                         | boolean                        | a machine translation of the original                        |
| `title`                              | keyword                        | `Art. 14 LIFD`                                               |
| `kind`                               | keyword                        | `article`, `preliminary`, `introduction`, `other`            |
| `articles`                           | keyword                        | `["14"]` (canonical, like the statute index)                 |
| `subdivision`                        | stored                         | `al. 1`, empty for the whole article                         |
| `act_abbr` / `act_abbrs`             | keyword                        | `LIFD` / `["DBG", "FDTA", "LIFD"]`                           |
| `sr`                                 | keyword                        | `642.11`, empty when unmapped                                |
| `act_id` / `act_title`               | keyword / stored               | the API's legislative act                                    |
| `number` / `position` / `paragraphs` | keyword / integer              | `12` / its rank / the version's count                        |
| `text`, `headings`                   | text (`.de` `.fr` `.it` `.en`) | the paragraph without footnotes; the headings above it       |
| `footnotes`                          | integer                        | footnotes of the paragraph (0 in a translation)              |
| `authors` / `editors`                | keyword                        | `["Jeremias Bentele", "Peter Hongler"]`                      |
| `citation` / `citation_stem`         | stored                         | `OK-Bentele/Hongler, Art. 14 LIFD N. 12` / without `N. 12`   |
| `citation_long`                      | stored                         | `Jeremias Bentele/Peter Hongler, Commentaire de l’art. …`    |
| `date`                               | date                           | `2026-12-08`                                                 |
| `url` / `commentary_url` / `pdf_url` | stored                         | `…/fr/kommentare/dbg14#p12` / without the anchor / `…/print` |
| `licence` / `licence_url`            | keyword / stored               | `CC BY 4.0` / `https://creativecommons.org/licenses/by/4.0/` |

`ElasticsearchCommentaryStore` reads it:

- `passages(sr, article, query, lang=, size=)` (the `DoctrinePort`): BM25 over
  `text.<lang>` (and `headings.<lang>` at half weight) of the version in the
  reader's language, filtered to the article, preliminary remarks weighed 0.7;
  without a version in that language, the originals in their own language. It
  returns the original's paragraph of the same number (one `mget`), so what is
  quoted and cited is the authors' text, with its own citation and link.
- `commentaries(sr, article, lang=)`: one entry per commentary on the article,
  the version in `lang` when there is one, else the original.
- `coverage()`: works, works on an act of the statute index, acts, paragraphs of
  the originals, the most recent date.

## Importing

```bash
makim django.import-commentaries --dry-run --limit 3   # fetch and parse 3, write nothing
makim django.import-commentaries                       # rebuild (reuse unchanged versions)
makim django.import-commentaries --no-reuse            # fetch everything again
# or: python manage.py import_commentaries [--dry-run --limit N] [--no-reuse] [--min-ratio 0.9]
```

Every run is a full rebuild into a new version of the alias:

1. list the commentaries in the four languages (9 pages each, 36 requests);
2. for each work, copy from the served index the versions it holds with the same
   date, fetch the others (one request each), find the original and the SR
   number;
3. bulk-index the work's paragraphs;
4. swap the alias, unless the list could not be read, Elasticsearch refused a
   paragraph, more than `--max-failed` (2 %) of the versions failed, or the new
   index holds fewer paragraphs than `--min-ratio` (90 %) of the served one; the
   new index is then deleted and the served one stays.

The log lists what was listed, fetched, reused and built, the original
languages, the works per act (SR) and the **unmapped acts** with their
abbreviations, then the failed versions, the versions without margin paragraphs
and the works whose original language is unknown. The first run fetches every
version (about 1,650 requests, 45 minutes); a weekly refresh fetches only new
and changed versions (a few dozen requests).

### Cadence

The platform publishes a few commentaries a week and revises some. A version's
date changes when it is revised, so the weekly run picks up new and revised
versions; a correction published without a new date is picked up by the monthly
run without reuse. On the VM of [deployment-hetzner.md](deployment-hetzner.md)
(deploy user's crontab), away from the other imports (Geneva Monday 03:37,
courts Wednesday 05:13, ECHR Friday 05:31 and the 2nd, Fedlex catalogue the
1st), both under one lock:

```cron
# m h dom mon dow
23 4 * * 0 flock -n /tmp/literev-commentary-import.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py import_commentaries >> /home/deploy/logs/commentary-import.log 2>&1
47 4 3 * * flock -n /tmp/literev-commentary-import.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py import_commentaries --no-reuse >> /home/deploy/logs/commentary-import.log 2>&1
```

A refused run exits non-zero and changes nothing; the next one starts over. The
import counts the index again for the coverage page when it ends.

Server steps for the first import: deploy, check that the statute catalogue file
exists (`manage.py fedlex_status`: the SR mapping reads the catalogue of acts in
force), run `makim django.import-commentaries --dry-run --limit 3`, then
`makim django.import-commentaries`, read the unmapped acts in its log, and add
the cron lines above.

## What is indexed

The platform on 12 December 2026: the full exploration download run through
`import_commentaries` offline, not an import into Elasticsearch.

- **403 commentaries** in 1,612 versions (each in German, French, Italian and
  English), every version read and split: **60,075 margin paragraphs** (de
  15,027, fr 15,011, it 15,019, en 15,018), **15,027 in the originals**.
- **Originals**: German 317, French 67, English 17, Italian 2. The footnote rule
  gave the original of 401 works; the other 2 needed their page (two versions
  with footnotes), and it matched the page for all 403.
- **Kinds** (paragraphs of the originals): article 14,519, preliminary remarks
  302, introductions 11, other 195 (the transitional provisions of the 2020
  company-law revision).

| Act (German / French)                            | Works | Paragraphs | SR (packaged catalogue)          |
| ------------------------------------------------ | ----: | ---------: | -------------------------------- |
| BPR / LDP (political rights)                     |    71 |      1,941 | server catalogue                 |
| DSG / LPD                                        |    63 |      1,907 | 235.1                            |
| BV / Cst.                                        |    48 |      2,545 | 101                              |
| GwG / LBA                                        |    33 |      1,482 | 955.0                            |
| OR / CO                                          |    33 |        998 | 220                              |
| IRSG / EIMP                                      |    29 |      1,166 | server catalogue                 |
| CCC (Cybercrime Convention)                      |    20 |        747 | treaty, not in the statute index |
| ZGB / CC                                         |    20 |        392 | 210                              |
| ZPO / CPC                                        |    16 |        917 | 272                              |
| SchKG / LP                                       |    15 |        531 | 281.1                            |
| StGB / CP                                        |    13 |        411 | 311.0                            |
| StPO / CPP                                       |    12 |        312 | 312.0                            |
| DBG / LIFD                                       |     6 |        378 | server catalogue                 |
| StHG / LHID                                      |     4 |        176 | server catalogue                 |
| MepV / ODim                                      |     4 |         64 | server catalogue                 |
| KGTG / LTBC                                      |     3 |        160 | server catalogue                 |
| HRegV / ORC                                      |     3 |        150 | server catalogue                 |
| KG / LCart                                       |     3 |         59 | server catalogue                 |
| LugÜ / CL (Lugano Convention)                    |     2 |         74 | treaty, not in the statute index |
| BankG / LB                                       |     1 |        265 | server catalogue                 |
| HMG / LPTh                                       |     1 |         67 | server catalogue                 |
| BGÖ / LTrans                                     |     1 |         48 | server catalogue                 |
| IPRG / LDIP                                      |     1 |         42 | 291                              |
| OR, transitional provisions of 2020 (no article) |     1 |        195 | none                             |

"Paragraphs" are those of the originals. The packaged catalogue (the 30 curated
acts, the one tests and this count use) maps 254 works. "Server catalogue":
federal acts in force, listed in the catalogue that `build_fedlex_catalogue`
writes on the server; the first import's log shows whether each one resolves.
The two treaties and the transitional provisions stay unmapped: they are indexed
without `sr`, so they are not offered with a statute article. One DBG commentary
is filed by the API under the data protection act; its titles map it to the DBG
all the same.

## Statute API and coverage

`GET /api/project/statutes/<act>/<article>/?lang=` carries `commentaries`: one
entry per commentary on the article (`title`, `kind`, `subdivision`, `language`,
`original_language`, `translated`, `authors`, `editors`, `citation` without a
margin number, `citation_long`, `date`, `paragraphs`, `url`, `pdf_url`,
`licence`, `licence_url`, `source`), empty when there is none or the commentary
index is unavailable (the article is answered all the same). The React article
views list them with the authors, editors, date, suggested citation, a link to
the commentary on Onlinekommentar.ch, the licence linked, and « machine
translation; the original prevails » for a translated version.

`GET /api/project/statutes/coverage/` adds `commentaries` (`commentaries`,
`mapped`, `acts`, `paragraphs`, `latest_date`, `built_on`; `null` when the index
is missing), cached for a day and counted again by each import; the coverage
page shows it under « Doctrine (Onlinekommentar.ch) ».
