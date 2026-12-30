import type { ReactNode } from "react";

import { LegalLinks } from "@/components/common/legal-links";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { Logo } from "@/components/layout/logo";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { authMessages } from "@/i18n/messages/auth";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * The signed-out pages (sign-in, sign-up, password reset, e-mail
 * confirmation): the brand panel beside the form on large screens, the form
 * alone on phones.
 */
export function AuthLayout({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  /** Below the form: links to the other account pages. */
  footer?: ReactNode;
}) {
  const t = useT(authMessages);
  useDocumentTitle(title);

  return (
    <div className="grid min-h-dvh bg-background lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden border-r border-sidebar-border bg-sidebar p-10 text-sidebar-foreground lg:flex lg:flex-col lg:justify-between xl:p-14">
        <div
          aria-hidden
          className="pointer-events-none absolute -top-48 -left-40 size-[42rem] rounded-full bg-primary/10 blur-3xl"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,hsl(var(--sidebar-border))_1px,transparent_1px),linear-gradient(to_bottom,hsl(var(--sidebar-border))_1px,transparent_1px)] bg-[size:56px_56px] [mask-image:radial-gradient(ellipse_at_top_left,black,transparent_75%)]"
        />
        <a href={routes.home} className="relative self-start rounded-md">
          <Logo />
        </a>
        <div className="relative max-w-md">
          <div aria-hidden className="mb-8 h-1 w-12 rounded-full bg-primary" />
          <p className="font-serif text-3xl leading-snug text-balance text-sidebar-accent-foreground xl:text-4xl">
            {t("brandHeadline")}
          </p>
          <p className="mt-5 text-sm leading-relaxed">
            {t("brandBody")}
          </p>
        </div>
        <p className="relative text-xs text-sidebar-foreground/70">
          {t("brandFooter")}
        </p>
      </aside>

      <main className="flex flex-col px-4 py-6 sm:px-6 lg:px-10">
        <div className="flex items-center justify-between gap-4">
          <a href={routes.home} className="rounded-md lg:invisible">
            <Logo />
          </a>
          <div className="flex items-center gap-1">
            <LanguageSwitcher />
            <ThemeToggle />
          </div>
        </div>
        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-sm motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-2 motion-safe:duration-300">
            <h1 className="font-serif text-[1.75rem] leading-tight font-semibold tracking-tight text-balance">
              {title}
            </h1>
            {description ? (
              <div className="mt-2 text-sm leading-relaxed text-muted-foreground">
                {description}
              </div>
            ) : null}
            <div className="mt-7">{children}</div>
            {footer ? (
              <div className="mt-7 text-sm text-muted-foreground">{footer}</div>
            ) : null}
          </div>
        </div>
        <LegalLinks className="justify-center" />
      </main>
    </div>
  );
}
