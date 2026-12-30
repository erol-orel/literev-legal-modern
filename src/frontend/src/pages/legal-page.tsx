import type { ReactNode } from "react";
import { Link } from "react-router";

import { LegalLinks } from "@/components/common/legal-links";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { Logo } from "@/components/layout/logo";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { rich } from "@/i18n/catalog";
import { privacy } from "@/i18n/legal/privacy";
import { terms } from "@/i18n/legal/terms";
import { legalMessages } from "@/i18n/messages/legal";
import { useLocale, useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";
import { formatDate } from "@/lib/utils";

const LINK = "text-primary-text underline underline-offset-2";
const OPENAI_LIST = "https://openai.com/policies/sub-processor-list/";
const FDPIC = "https://www.edoeb.admin.ch/";

const DOCUMENTS = { terms, privacy };

/** Who answers for the site, as the deployment names them (`LEGAL_*`). */
function Seller() {
  const { legal } = useAppContext();
  return (
    <address className="rounded-lg border bg-card px-4 py-3 not-italic">
      {["LiteRev Legal", legal.name, legal.address, legal.uid]
        .filter(Boolean)
        .map((line) => (
          <span key={line} className="block">
            {line}
          </span>
        ))}
      <a href={`mailto:${legal.email}`} className={LINK}>
        {legal.email}
      </a>
    </address>
  );
}

/** `/legal/terms/` and `/legal/privacy/`, readable without an account. */
export function LegalPage({ document }: { document: keyof typeof DOCUMENTS }) {
  const { legal } = useAppContext();
  const t = useT(legalMessages);
  const { version, texts } = DOCUMENTS[document];
  const text = texts[useLocale()];
  useDocumentTitle(text.title);

  const external = (href: string, label: string) => (
    <a href={href} target="_blank" rel="noreferrer" className={LINK}>
      {label}
    </a>
  );
  const nodes: Record<string, ReactNode> = {
    email: (
      <a href={`mailto:${legal.email}`} className={LINK}>
        {legal.email}
      </a>
    ),
    privacy: (
      <Link to={routes.privacy} className={LINK}>
        {t("thePrivacy")}
      </Link>
    ),
    openai: external(OPENAI_LIST, t("openaiList")),
    fdpic: external(FDPIC, t("fdpic")),
  };

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b">
        <div className="mx-auto flex h-16 max-w-3xl items-center justify-between gap-4 px-4 sm:px-6">
          <a href={routes.home} className="rounded-md">
            <Logo />
          </a>
          <div className="flex items-center gap-1">
            <LanguageSwitcher />
            <ThemeToggle />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
        <h1 className="font-serif text-3xl font-semibold tracking-tight text-balance">
          {text.title}
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {t("version", { date: formatDate(version) })}
        </p>
        {text.sections.map((section) => (
          <section key={section.title} className="mt-8 space-y-3">
            <h2 className="text-base font-semibold">{section.title}</h2>
            {section.body.map((block, index) =>
              Array.isArray(block) ? (
                <ul
                  key={index}
                  className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed"
                >
                  {block.map((item) => (
                    <li key={item}>{rich(item, nodes)}</li>
                  ))}
                </ul>
              ) : block === "{seller}" ? (
                <Seller key={index} />
              ) : (
                <p key={index} className="text-sm leading-relaxed">
                  {rich(block, nodes)}
                </p>
              ),
            )}
          </section>
        ))}
      </main>
      <footer className="border-t">
        <LegalLinks className="mx-auto max-w-3xl px-4 py-6 sm:px-6" />
      </footer>
    </div>
  );
}
