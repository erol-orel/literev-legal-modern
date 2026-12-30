import { Link } from "react-router";

import { rich } from "@/i18n/catalog";
import { legalMessages } from "@/i18n/messages/legal";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";
import { cn } from "@/lib/utils";

/** Links to the terms and the privacy notice, for the foot of a page. */
export function LegalLinks({ className }: { className?: string }) {
  const t = useT(legalMessages);
  return (
    <nav
      aria-label={t("legalNav")}
      className={cn(
        "flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground",
        className,
      )}
    >
      <Link to={routes.terms} className="hover:text-foreground hover:underline">
        {t("terms")}
      </Link>
      <Link
        to={routes.privacy}
        className="hover:text-foreground hover:underline"
      >
        {t("privacy")}
      </Link>
    </nav>
  );
}

/**
 * What the user accepts by signing up or paying, beside the button. The
 * links open a new tab: the form keeps what was typed.
 */
export function LegalConsent({ action }: { action: "signup" | "order" }) {
  const t = useT(legalMessages);
  const link = (to: string, label: string) => (
    <Link
      to={to}
      target="_blank"
      className="text-primary-text underline underline-offset-2"
    >
      {label}
    </Link>
  );
  return (
    <p className="text-xs leading-relaxed text-muted-foreground">
      {rich(t(action === "signup" ? "acceptSignup" : "acceptOrder"), {
        terms: link(routes.terms, t("theTerms")),
        privacy: link(routes.privacy, t("thePrivacy")),
      })}
    </p>
  );
}
