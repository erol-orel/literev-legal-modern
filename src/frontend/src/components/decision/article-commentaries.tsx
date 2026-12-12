import { ExternalLink } from "lucide-react";

import type { StatuteCommentary } from "@/api/research";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
import { cn, formatDate } from "@/lib/utils";

/** The platform is a name: the same in every language. */
const PUBLISHER = "Onlinekommentar.ch";

/**
 * The commentaries on a statute article (onlinekommentar.ch), each with
 * the attribution its CC BY 4.0 licence asks for: authors, title, link,
 * licence, and whether the text shown there is a machine translation.
 */
export function ArticleCommentaries({
  commentaries,
  className,
}: {
  commentaries: StatuteCommentary[];
  className?: string;
}) {
  const t = useT(decisionMessages);
  if (commentaries.length === 0) return null;
  return (
    <section
      className={cn("space-y-2 font-sans", className)}
      aria-label={t("commentariesTitle")}
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {t("commentariesTitle")}
      </p>
      <ul className="space-y-2">
        {commentaries.map((commentary) => (
          <li
            key={commentary.url || commentary.title}
            className="space-y-0.5 text-sm"
          >
            <p>
              <span className="font-medium">
                {commentary.authors.join(", ")}
              </span>
              {commentary.title && (
                <>
                  {" · "}
                  <span lang={commentary.language || undefined}>
                    {commentary.title}
                  </span>
                </>
              )}
            </p>
            <p className="text-xs text-muted-foreground">
              {[
                commentary.editors.length > 0 &&
                  t("commentaryEditors", {
                    editors: commentary.editors.join(", "),
                  }),
                commentary.date && formatDate(commentary.date),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {commentary.citation && (
              <p className="text-xs text-muted-foreground">
                {t("commentaryCitation", { citation: commentary.citation })}
              </p>
            )}
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              {commentary.url && (
                <a
                  href={commentary.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-primary-text hover:underline"
                >
                  <ExternalLink className="size-3" aria-hidden />
                  {PUBLISHER}
                  <span className="sr-only">{t("newTab")}</span>
                </a>
              )}
              {commentary.licence && (
                <span>
                  {t("commentaryLicence")}{" "}
                  {commentary.licence_url ? (
                    <a
                      href={commentary.licence_url}
                      target="_blank"
                      rel="noopener noreferrer license"
                      className="text-primary-text hover:underline"
                    >
                      {commentary.licence}
                      <span className="sr-only">{t("newTab")}</span>
                    </a>
                  ) : (
                    commentary.licence
                  )}
                </span>
              )}
            </p>
            {commentary.translated && (
              <p className="text-xs italic text-muted-foreground">
                {t("commentaryTranslated")}
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
