# ADR 0013 — Themes by UMAP and k-means

- **Status:** Accepted
- **Date:** 2026-12-31
- **Deciders:** LiteRev maintainers
- **Supersedes:** the clustering choice of [ADR 0010](0010-dossier-in-steps.md)
  (PaCMAP and HDBSCAN); its other decisions stand

## Context

A dossier's decisions, all on one question, form no dense islands. HDBSCAN left
28 % of them out, which the app then gave to the nearest theme, and often found
one huge theme. PaCMAP also brought `faiss` in for its neighbour search.

## Decision

`lr_clustering.semantic_themes` reduces the centred embeddings with UMAP (8
dimensions to cluster, 2 for the map) and groups them with k-means. The number
of themes, 2 for a few dozen decisions, 4 to 8 for three hundred, at most 12, is
the one with the best silhouette of the full embeddings; a number that gives a
theme of fewer than 4 decisions is taken only when every number does.

Measured on 21 production dossiers of about 300 decisions. « Same articles »
does not depend on the embeddings: how much more alike the statute articles
cited by two decisions of one theme are than those of two themes.

| Mean over the dossiers                        | PaCMAP + HDBSCAN | UMAP + k-means |
| --------------------------------------------- | ---------------- | -------------- |
| Same articles                                 | 1.84             | 2.09           |
| Agreement when 10 % of the decisions leave    | 0.53             | 0.76           |
| Left out, then given to the nearest theme     | 28 %             | none           |
| Largest theme                                 | 27 %             | 19 %           |
| Themes apart on the map (silhouette)          | 0.28             | 0.42           |

Samples of the same decisions from 20 to 5,200 also give usable themes (a tenth
of a second to a minute and a half), and maps built at once in several threads
equal those built alone.

## Alternatives rejected

- **UMAP + HDBSCAN:** no better on the articles than before (1.87), and
  decisions still left out.
- **k-means without a reduction:** better on the articles (2.04), but as
  unstable as before (0.53).
- **t-SNE for the map:** keeps neighbours as well, but the themes overlap more.

## Consequences

- `pacmap`, `hdbscan` and `faiss` are no longer dependencies.
- The maps stored before keep their themes until rebuilt.
- The dossiers measured are of one size and mostly of one field of law: measure
  again when the use widens.
