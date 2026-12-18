/**
 * The colour of a theme on the map, its card and the decisions' filter:
 * the eight largest themes take the categorical palette in its fixed order
 * (`--theme-1` … `--theme-8` in `index.css`, light and dark), the others a
 * neutral grey. A colour follows the theme's rank in the dossier, never its
 * place on screen; it is never the only cue (titles, legend, names).
 */
export const THEME_COLOURS = 8;

export function themeColour(rank: number): string {
  return rank >= 0 && rank < THEME_COLOURS
    ? `var(--theme-${rank + 1})`
    : "hsl(var(--muted-foreground))";
}

/** Each theme's colour by its id, the themes in their order (largest first). */
export function themeColours(
  themes: { cluster_id: number }[],
): Map<number, string> {
  return new Map(themes.map((theme, rank) => [theme.cluster_id, themeColour(rank)]));
}
