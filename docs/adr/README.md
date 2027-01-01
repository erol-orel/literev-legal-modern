# Architecture Decision Records

Short, dated records of decisions that are expensive to reverse — the ones a
future contributor will want the _why_ for, not just the _what_. Each ADR states
the context, the decision, and the alternatives that were rejected and why. They
are immutable once accepted: a later decision that changes course gets its own
ADR that supersedes the earlier one.

| ADR                                                   | Status   | Summary                                                                                                                                                                             |
| ----------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [0001](0001-consolidate-retrieval-and-inference.md)   | Proposed | Collapse to a single hybrid store (Elasticsearch) and self-hosted inference; retire Chroma                                                                                          |
| [0002](0002-case-law-elision-analyzer-and-aliases.md) | Proposed | Elision analyzer on case-law text fields; every case-law source behind a versioned alias                                                                                            |
| [0003](0003-account-pages-in-react.md)                | Accepted | Account pages in React on django-allauth's headless API; allauth serves no HTML                                                                                                     |
| [0004](0004-interface-languages.md)                   | Accepted | Interface in French (default), German, Italian and English from typed catalogs; no library                                                                                          |
| [0005](0005-doctrine-onlinekommentar.md)              | Accepted | Doctrine from Onlinekommentar.ch (CC BY 4.0), one ES document per margin paragraph and language; the original is cited                                                              |
| [0006](0006-section-rag-on-elasticsearch-only.md)     | Superseded | Section RAG reads Elasticsearch `<source>_sections` only; ChromaDB removed                                                                                                          |
| [0007](0007-dossier-single-object.md)                 | Accepted | One object, the dossier, for research and corpus analysis; three navigation entries, tabs Réponse, Sources (step 1), Jurisprudence, Analyse (step 2)                                |
| [0008](0008-corpus-analysis-of-a-research.md)         | Accepted | The corpus analysis of a research: a project linked to it (`Project.research`), the decisions found in the memo (`search_trace.found`), the corpus dossier `/dossiers/corpus/<id>/` |
| [0009](0009-keyword-search-inside-the-dossier.md)     | Accepted | The keyword search lives in the dossier: « Jurisprudence » analyses the decisions found or a Boolean query; the expert page `/search/` and its project endpoint removed             |
| [0010](0010-dossier-in-steps.md)                      | Proposed | The dossier in steps: Question → Décisions → Thèmes (by meaning, automatic) → Interroger → Réponse; themes from decision embeddings centred per language, drawn in React            |
| [0011](0011-dossiers-shared-with-a-user.md)           | Accepted | A user sees and works on every dossier of another (`DossierShare`, set in the admin); only the owner deletes                                                                        |
| [0012](0012-paid-access-with-stripe.md)               | Accepted | Paid access by prepaid credits (single, pack, month) on Stripe's hosted pages; access codes and the users of before stay free; off by default |
| [0013](0013-themes-by-umap-and-k-means.md)            | Accepted | Themes by UMAP and k-means instead of PaCMAP and HDBSCAN, measured on the production dossiers |
