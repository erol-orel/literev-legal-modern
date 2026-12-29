# ADR 0011 — Dossiers shared with a user

- **Status:** Accepted
- **Date:** 2026-12-20
- **Deciders:** LiteRev maintainers

## Context

A research and a corpus project are their owner's alone: another user's id
answers 404 (only the corpus projects of the whole collection, started by a
staff member, are shared with everyone). The team needs one account, `literev`,
to see the dossiers of two colleagues, `sebastien` and `nicolas`, including the
ones they make later, without copying them: a copy would be stale while the
research runs and would miss the later ones.

## Decision

A model `DossierShare(owner, viewer)`, set in the Django admin: the viewer sees
every dossier of the owner, research and corpus projects, now and later, as if
it were their own. Every access check that allowed the owner allows the user ids
`owner_ids(user)` returns (`libs/dossier_sharing.py`): the user and every owner
sharing with them. Deleting and restarting stay the owner's. The list marks a
shared dossier « De sebastien » (`shared_by` in the research and project list
items) and offers no delete on it. What the viewer adds is theirs: a re-run or a
follow-up is the viewer's research; an analysis started from a shared research
belongs to the research's owner, like the research, and only the owner may
replace it (`replace`: 403 for the viewer). A question asked in « Interroger »
is its asker's: the asker or the project's owner may delete it
(`ProjectRAG.user`). The access log records the viewer's reads under the
viewer's name, with the research's owner as its owner.

## Consequences

- One row per owner and viewer; a share goes one way.
- The viewer's refinements and selections in a corpus project
  (`ProjectRefinement`, `TableChoice`) stay per user: another user's answer 404.
- No share is made at sign-up: the admin adds them.
