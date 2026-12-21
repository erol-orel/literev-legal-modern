# Adverse authority & the citation graph

The feature no generic RAG has and every litigator needs: proactively surface
the decisions **against** a position (adverse and distinguishing authority) and
flag when a cited decision has itself been **overturned or criticised** ("is
this still good law?"). A tool that only confirms is worth less than one that
warns.

This is built in phases; each is independently useful.

## Phase 1 — extract citations, build the graph (this repo)

Every Swiss decision cites others by a stable, language-independent form —
`ATF`/`BGE`/`DTF <vol> <part> <page>` for the published leading cases and the
Federal Court docket `<chamber>_<seq>/<year>` for the rest.
`lr_legal.extract_citations` recognises both (see
[`case_citations.py`](../libs/lr-legal/src/lr_legal/case_citations.py)); it is
pure and unit-tested, and deliberately conservative — a wrong citation edge is
worse than a missing one. `lr_legal.find_citation_spans` (the decision viewer's
links, « Cited by », the treatment classifier) also finds the leading decisions
listed after another one without their own prefix, after `;`, `,` or `et` /
`und` / `e`: `ATF 145 III 72 consid. 2.1 et 143 III 10`, `BGE 145 III 72 E. 2.1
und 143 III 10`. A number joined to a pinpoint stays part of it
(`consid. 2 et 3`) unless a part and a page follow it.

`build_citation_graph` runs that over the corpus:

```bash
python manage.py build_citation_graph --index bundesgericht --output graph.json
# or across chambers, capped for a first look:
python manage.py build_citation_graph \
    --index chambre_administrative,chambre_penale --limit 5000
```

The output is a directed graph — the edge list plus each decision's **in-degree**
(how often it is cited). In-degree alone already gives you "leading decisions"
(the most-cited authorities in a topic) to rank or badge in search and RAG
results. It runs on the VM, where Elasticsearch holds the decisions.

## Phase 2 — classify the treatment (implemented)

An edge says A cites B; it does not say _how_. `lr_legal.classify_treatment`
reads one citation in its sentence and labels it **overruled**, **criticized**
or **distinguished**, else neutral **cited**. It is a deterministic,
multilingual (fr/de/it) rule set, chosen over an LLM on purpose: a treatment
label drives a professional-stakes warning, so it must be reproducible and its
evidence (the passage) inspectable.

Every rule ties the cue to _this_ citation, not to the passage around it:

- **overruled**: the citation is the reference of « la jurisprudence
  antérieure » / « die frühere Rechtsprechung » in a sentence about a change
  (« en modification de la jurisprudence antérieure (ATF 134 IV 132) »), the
  subject of « überholt », or the object of « abandonner la jurisprudence ».
  « Revirement de jurisprudence » and « Praxisänderung » are not cues: in
  citing passages they name the decision that made the change far more often
  than the one it overruled.
- **criticized**: the case law is reported as criticised, right after the
  citation (« Cette jurisprudence a été critiquée par une partie de la
  doctrine », « BGE … wird in der Lehre kritisiert »). A party criticising the
  facts is not one.
- **distinguished**: the court sets the present case apart from the cited one
  (« contrairement à l'arrêt 6B_461/2018 », « anders als in BGE 142 IV 307 »,
  « le cas d'espèce se distingue des arrêts … », « Der vorliegende Fall
  unterscheidet sich vom genannten Bundesgerichtsentscheid »).

Cues match at word starts only, and a cue negated earlier in its clause
(« ne sauraient conduire à un revirement », « weder eine Praxisänderung ») does
not count. The rules can still be wrong: they read wording, not the law, so the
viewer shows every label other than « Cited » with a question mark and its
passage.

### The 90% rule and the probe

A label ships only while a probe of the corpus finds at least nine in ten of its
instances right, checked by eye (at least 30 instances, or every instance when
there are fewer). Otherwise the label is removed and the citing decision shows
as plain « Cited » with its passage.

Probe of December 2026 on the local index (3,831 decisions, every case-law
source): `find_citation_spans` over every full text gave 73,935 citations; each
was classified in its text.

| Label         | Instances | Checked | Right | Precision |
| ------------- | --------: | ------: | ----: | --------: |
| overruled     |        14 |      14 |    14 |      100% |
| criticized    |        12 |      12 |    12 |      100% |
| distinguished |        30 |      30 |    30 |      100% |
| cited         |    73,879 |       — |     — |         — |

- **« followed » was removed.** The earlier rules labelled 1,464 citations
  « followed » (« selon la jurisprudence », « de jurisprudence constante »). In
  a sample of 30, none showed the court applying or confirming the cited
  decision rather than restating it; it was a mention with a stock phrase. The
  same earlier rules labelled 305 citations « criticized » and 107
  « distinguished », mostly from cues that were not tied to the citation; they
  were rewritten into the rules above.
- **Caveats.** The probe set was also the development set: the rules were
  narrowed on these passages, so the figures are an upper bound for unseen
  text. The local index holds few decisions per court, so the counts are small;
  recall was not measured (a treatment worded otherwise stays « cited »).
  Repeat the probe after a large import, with a fresh sample.
- The search that finds the negative treatments on any page (below) returned
  every one of the 26 overruled and criticized instances whose cited decision is
  searchable by a phrase, and no other decision.

`treatment_cues(treatment)` exposes, per label, words every passage carrying it
contains, so a search can find candidates before the classifier confirms them.
`build_citation_edges(records, with_treatment=True)` attaches the label to each
edge, and `build_citation_graph` (which reads `document_text`, or
`raw_document_text` in older indexes) aggregates the **`treated_negatively`**
set: decisions with incoming _overruled_/_criticized_ edges, the "verify: still
good law?" list.

## Subsequent history (implemented)

Whether a decision was set aside on appeal matters more than how it is cited.
`lr_legal.appeal_ruling(text, phrases, decision_date)` reads a later decision's
header and operative part:

- the header must name the decision under appeal after « recours contre » /
  « Beschwerde gegen » / « ricorso contro », by one of its citation phrases
  **and** its date (« du 12 mars 2020 », « vom 2. Mai 2019 », « 12.3.2020 »).
  The case number alone is not enough: in the probe it named another decision
  of the same procedure in 9 of 30 pairs;
- the operative part (« Par ces motifs », « Demnach erkennt das
  Bundesgericht », « Per questi motivi ») says what the appeal did: **set
  aside** (« admis », « gutgeheissen », « annulé »), **partly set aside**
  (« partiellement admis », « teilweise gutgeheissen », or allowed and
  dismissed in part) or **dismissed** (« rejeté », « abgewiesen »,
  « irrecevable », « nicht eingetreten »). Without such words there is no
  ruling.

Probe on the same index: every decision whose header has an appeal clause (430:
318 Federal Court, 88 Bern, 19 Zurich, 4 Federal Criminal Court, 1 ATF).

| Outcome          | Found | Checked | Right |
| ---------------- | ----: | ------: | ----: |
| set aside        |    42 |      30 |    30 |
| partly set aside |    94 |      30 |    30 |
| dismissed        |   193 |      30 |    30 |
| no outcome       |   101 |       — |     — |

Of the pairs where both decisions are in the index, 21 have a header naming the
appealed decision's case number and date; all 21 are right (11 dismissed, 5
partly set aside, 5 set aside). « No outcome » is mostly the Bern and Zurich
layout, whose operative part has none of the formulas: such a ruling is not
shown rather than guessed. Recall is limited to decisions in the index, to
headers that cite the appealed decision as it is cited elsewhere (a Vaud
« CAPE » reference is not), and to rulings dated like the decision (a reasoned
judgment dated after its operative part is missed).

## Phase 3 — surface it in the product

- **In the RAG result** *(not built)*: a "still good law?" badge on each cited
  decision. The badge component was removed while no API sent the field; it
  needs the graph built on the VM and stored, the answer serializer to send a
  `document.treatment` from the `treated_negatively` / edge data by the
  decision's `record_key`, and then the badge (overruled → destructive,
  criticized → warning, distinguished → outline) in `SourceCard`.
- **In the document view** *(shipped)*: the decision viewer's « Cited by (N) »
  tab (`GET /api/project/decisions/<source>/<record_key>/cited-by/`, see
  [legal-research.md](legal-research.md)) searches the decision's citation
  forms as phrases across every case-law index at query time — no precomputed
  graph needed — and lists the citing decisions, newest first, with the
  passages around the citation and their treatment. Inferred treatments are
  shown as things to check ("Distinguished?", "Criticized?", "Overruled?"),
  each with its explanation as visible text. A second search in the same
  `msearch` (an `intervals` query: an overruled or criticized cue within 60
  positions of a citation form, 30 candidates) surfaces the negative ones
  whatever the page; each candidate's full text is classified in Python and
  only confirmed ones are shown. The subsequent history (above) is shown at the
  top of the viewer, and a ruling on an appeal is marked in the list. The
  "cites" direction is the clickable references in the text (the decision
  object's `links`).
- **In search** *(next)*: rank by authority (in-degree) or filter out
  negatively-treated decisions.

## Why a graph, not just per-answer prompting

Asking the LLM "is this overruled?" per answer is unreliable and can't see
beyond the documents in the current question. A precomputed graph over the
**whole corpus** is deterministic, explainable (you can show the citing
passage), and complete — exactly the properties a professional-stakes tool
needs. Phase 1 is the foundation the rest builds on.
