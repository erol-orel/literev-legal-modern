/**
 * What a question of « Interroger » is asked to, kept in `?scope=`: the
 * selection (no param), a theme (`theme:<cluster id>`) or a decision and
 * its neighbours (`near:<document id>`).
 */
export type AskScope =
  | { kind: "theme"; clusterId: number }
  | { kind: "near"; documentId: number };

export function scopeParam(scope: AskScope): string {
  return scope.kind === "theme"
    ? `theme:${scope.clusterId}`
    : `near:${scope.documentId}`;
}

export function parseScope(raw: string | null | undefined): AskScope | null {
  const match = /^(theme|near):(\d+)$/.exec(raw ?? "");
  if (!match) return null;
  const id = Number(match[2]);
  return match[1] === "theme"
    ? { kind: "theme", clusterId: id }
    : { kind: "near", documentId: id };
}
