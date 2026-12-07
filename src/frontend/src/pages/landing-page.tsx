import {
  ArrowRight,
  BadgeCheck,
  BookOpenText,
  CalendarClock,
  ClipboardList,
  FileDown,
  FileSearch,
  GitBranch,
  Gavel,
  Landmark,
  Layers,
  ListOrdered,
  MessageSquareText,
  Network,
  Quote,
  Scale,
  ScanSearch,
  ShieldCheck,
  TableProperties,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { Logo, LogoMark } from "@/components/layout/logo";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Button } from "@/components/ui/button";
import { useAppContext } from "@/hooks/use-app-context";
import { cn } from "@/lib/utils";

const SECTIONS = [
  { id: "how-it-works", label: "How it works" },
  { id: "verification", label: "Verification" },
  { id: "practice", label: "For practice" },
  { id: "corpus-review", label: "Corpus review" },
];

const STEPS: Array<{ icon: LucideIcon; title: string; body: string }> = [
  {
    icon: MessageSquareText,
    title: "Ask",
    body: "Describe the situation and the question in plain language — in French, German, Italian or English.",
  },
  {
    icon: ScanSearch,
    title: "Search",
    body: "The assistant sets out the issues, then searches the federal statutes and the case law of every court level, in each language.",
  },
  {
    icon: BookOpenText,
    title: "Read",
    body: "It reads the relevant decisions in full and draws out their holdings, pinpoint quotes and amounts.",
  },
  {
    icon: ShieldCheck,
    title: "Verify",
    body: "Each citation, quote and figure is checked against the sources before the memo is shown to you.",
  },
];

const PRACTICE: Array<{ icon: LucideIcon; title: string; body: string }> = [
  {
    icon: GitBranch,
    title: "Scenarios",
    body: "Each fact the question leaves open becomes an “if … then …” scenario, with its outcome and amount range.",
  },
  {
    icon: CalendarClock,
    title: "Procedure and deadlines",
    body: "The procedural steps and their deadlines, with the provisions they rest on.",
  },
  {
    icon: TableProperties,
    title: "Comparable awards",
    body: "Amounts awarded in comparable decisions, sortable by year, amount, days or daily rate.",
  },
  {
    icon: ClipboardList,
    title: "Court preparation",
    body: "A pleading outline, the evidence to gather, questions for the client and a checklist.",
  },
  {
    icon: ListOrdered,
    title: "Draft outline",
    body: "A numbered outline of the filing, ready to copy into your draft.",
  },
  {
    icon: FileDown,
    title: "Word export",
    body: "Export the memo to Word, copy it as text or print it, with the citations spelled out.",
  },
];

const VERIFICATION_POINTS = [
  "The memo cites only the statutes and decisions the research retrieved.",
  "Quotes are matched against the full text of the decision, with their pinpoint.",
  "Amounts and figures are compared with the source; unsupported ones are removed.",
  "Deadlines are flagged for you to confirm before you rely on them.",
];

/** A small uppercase label above a section heading. */
function Eyebrow({ children }: { children: ReactNode }) {
  return (
    <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary-text">
      {children}
    </p>
  );
}

function SectionHeading({
  eyebrow,
  title,
  lead,
  id,
  className,
}: {
  eyebrow: string;
  title: string;
  lead?: string;
  id: string;
  className?: string;
}) {
  return (
    <div className={cn("max-w-2xl space-y-3", className)}>
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2
        id={id}
        className="text-3xl font-semibold tracking-tight text-balance text-foreground sm:text-4xl"
      >
        {title}
      </h2>
      {lead && (
        <p className="text-base leading-relaxed text-pretty text-muted-foreground sm:text-lg">
          {lead}
        </p>
      )}
    </div>
  );
}

/** A tiny Swiss cross for the eyebrow. */
function SwissCross() {
  return (
    <span
      aria-hidden
      className="relative inline-flex size-3.5 items-center justify-center rounded-[3px] bg-[#d52b1e]"
    >
      <span className="absolute h-[55%] w-[18%] rounded-[1px] bg-white" />
      <span className="absolute h-[18%] w-[55%] rounded-[1px] bg-white" />
    </span>
  );
}

/** A "verified" chip, as the memo shows next to checked items. */
function VerifiedChip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-success/30 bg-success/10 px-2 py-0.5 text-[0.68rem] font-medium whitespace-nowrap text-success">
      <BadgeCheck className="size-3" aria-hidden />
      {children}
    </span>
  );
}

/** A grey bar standing for a line of text in the illustration. */
function TextLine({ className }: { className?: string }) {
  return <span className={cn("block h-2 rounded-full bg-muted", className)} />;
}

/**
 * The product, drawn in HTML: a memo answering a question on a lease, its
 * answer citing art. 273 al. 1 CO (with the article's text, as in the memo)
 * and case-law rows marked as verified. The statute text is the real one;
 * the case law is abstract on purpose.
 */
function MemoIllustration() {
  return (
    <div
      aria-hidden
      className="relative mx-auto w-full max-w-lg select-none lg:mx-0"
      lang="fr"
    >
      <div className="absolute -inset-6 -z-10 rounded-[2.5rem] bg-primary/15 blur-3xl dark:bg-primary/10" />
      <div className="overflow-hidden rounded-2xl border bg-card shadow-elevated">
        <div className="flex items-center gap-2 border-b bg-muted/40 px-4 py-2.5">
          <span className="flex gap-1.5">
            <span className="size-2.5 rounded-full bg-foreground/15" />
            <span className="size-2.5 rounded-full bg-foreground/15" />
            <span className="size-2.5 rounded-full bg-foreground/15" />
          </span>
          <span className="ml-2 text-xs font-medium text-muted-foreground">
            Research memo
          </span>
          <span className="ml-auto">
            <VerifiedChip>Citations vérifiées</VerifiedChip>
          </span>
        </div>

        <div className="space-y-5 p-5 sm:p-6">
          <div className="rounded-xl bg-muted/60 px-4 py-3">
            <p className="text-[0.65rem] font-semibold uppercase tracking-wider text-muted-foreground">
              Question
            </p>
            <p className="mt-1 text-sm text-foreground">
              Dans quel délai un locataire genevois peut-il contester la
              résiliation de son bail ?
            </p>
          </div>

          <div className="space-y-2">
            <p className="text-[0.65rem] font-semibold uppercase tracking-wider text-muted-foreground">
              Réponse courte
            </p>
            <p className="font-serif text-[0.98rem] leading-7 text-foreground">
              Le locataire doit saisir l'autorité de conciliation dans les 30
              jours qui suivent la réception du congé{" "}
              <span className="inline-flex translate-y-[-1px] items-center rounded-md border border-primary/40 bg-primary/15 px-1.5 font-sans text-[0.7rem] font-semibold text-primary-text">
                S1
              </span>
              .
            </p>
            <div className="flex items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-xs text-foreground">
              <CalendarClock
                className="size-4 shrink-0 text-primary-text"
                aria-hidden
              />
              <span>
                <span className="font-semibold">Délai :</span> 30 jours dès
                la réception du congé
              </span>
            </div>
          </div>

          <div className="space-y-2.5">
            <p className="text-[0.65rem] font-semibold uppercase tracking-wider text-muted-foreground">
              Jurisprudence
            </p>
            {[
              { level: "Fédéral", width: "w-4/5" },
              { level: "Cantonal · GE", width: "w-3/5" },
            ].map((row) => (
              <div
                key={row.level}
                className="flex items-center gap-3 rounded-xl border px-3 py-2.5"
              >
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                  <Gavel className="size-4" />
                </span>
                <span className="min-w-0 flex-1 space-y-1.5">
                  <span className="block text-[0.7rem] font-semibold text-foreground">
                    {row.level}
                  </span>
                  <TextLine className={row.width} />
                </span>
                <VerifiedChip>Citation</VerifiedChip>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* The statute the answer cites, as its preview card shows it. */}
      <div className="absolute -bottom-10 -right-2 w-64 rounded-xl border bg-popover p-4 shadow-elevated motion-safe:animate-float sm:-right-8 sm:w-72">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Landmark className="size-3.5 text-primary-text" />
            Art. 273 al. 1 CO
          </span>
          <span className="text-[0.65rem] font-medium text-muted-foreground">
            Fedlex
          </span>
        </div>
        <p className="mt-2 font-serif text-[0.8rem] leading-relaxed text-foreground/90">
          « La partie qui veut contester le congé doit saisir l'autorité de
          conciliation dans les 30 jours qui suivent la réception du congé. »
        </p>
      </div>
    </div>
  );
}

/** The verification report, drawn in HTML. */
function VerificationIllustration() {
  const rows: Array<{
    icon: LucideIcon;
    label: string;
    detail: string;
    state: "ok" | "check";
  }> = [
    {
      icon: Scale,
      label: "Citations",
      detail: "Each one resolves to a retrieved statute or decision",
      state: "ok",
    },
    {
      icon: Quote,
      label: "Quotes",
      detail: "Found word for word in the decision, at the pinpoint",
      state: "ok",
    },
    {
      icon: TableProperties,
      label: "Amounts",
      detail: "Present in the source they are attributed to",
      state: "ok",
    },
    {
      icon: CalendarClock,
      label: "Deadlines",
      detail: "Flagged for you to confirm",
      state: "check",
    },
  ];
  return (
    <div
      aria-hidden
      className="relative mx-auto w-full max-w-md select-none lg:mx-0"
    >
      <div className="absolute -inset-6 -z-10 rounded-[2.5rem] bg-success/10 blur-3xl" />
      <div className="overflow-hidden rounded-2xl border bg-card shadow-elevated">
        <div className="flex items-center gap-2 border-b px-5 py-3.5">
          <ShieldCheck className="size-4 text-success" />
          <span className="text-sm font-semibold text-foreground">
            Verification
          </span>
        </div>
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.label} className="flex items-center gap-3 px-5 py-3.5">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                <row.icon className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium text-foreground">
                  {row.label}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {row.detail}
                </span>
              </span>
              {row.state === "ok" ? (
                <BadgeCheck className="size-5 shrink-0 text-success" />
              ) : (
                <TriangleAlert className="size-5 shrink-0 text-warning" />
              )}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function Hero({ loginUrl }: { loginUrl: string }) {
  return (
    <section
      aria-labelledby="hero-heading"
      className="relative isolate overflow-hidden"
    >
      <div
        aria-hidden
        className="absolute inset-0 -z-10 bg-dot-grid mask-[radial-gradient(ellipse_70%_60%_at_50%_0%,black,transparent)]"
      />
      <div
        aria-hidden
        className="absolute left-1/2 top-24 -z-10 h-96 w-4xl max-w-full -translate-x-1/2 rounded-full bg-primary/15 blur-3xl dark:bg-primary/8"
      />
      <div className="mx-auto grid max-w-6xl items-center gap-16 px-4 pb-24 pt-14 sm:px-6 sm:pt-20 lg:grid-cols-[1.05fr_1fr] lg:gap-12 lg:pb-32 lg:pt-24">
        <div className="space-y-7 motion-safe:animate-slide-up">
          <p className="inline-flex items-center gap-2 rounded-full border bg-card/80 px-3 py-1 text-xs font-medium text-foreground shadow-xs backdrop-blur">
            <SwissCross />
            Swiss legal research
          </p>
          <h1
            id="hero-heading"
            className="text-4xl font-semibold leading-[1.08] tracking-tight text-balance text-foreground sm:text-5xl lg:text-[3.5rem]"
          >
            Ask a legal question.{" "}
            <span className="block font-serif font-medium italic text-primary-text">
              Get a verified research memo.
            </span>
          </h1>
          <p className="max-w-xl text-lg leading-relaxed text-pretty text-muted-foreground">
            Federal statutes from Fedlex, federal and cantonal case law in
            French, German and Italian, and ECtHR judgments — every citation,
            quote and figure checked against the source.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Button asChild size="lg">
              <a href={loginUrl}>
                Sign in <ArrowRight aria-hidden />
              </a>
            </Button>
            <Button asChild size="lg" variant="outline">
              <a href="#how-it-works">How it works</a>
            </Button>
          </div>
          <p className="text-sm text-muted-foreground">
            The memo is written in the language of your question.
          </p>
        </div>
        <div className="pb-10 motion-safe:animate-slide-up motion-safe:[animation-delay:120ms] lg:pb-0">
          <MemoIllustration />
        </div>
      </div>
    </section>
  );
}

function SourcesStrip() {
  const sources: Array<{ icon: LucideIcon; name: string; detail: string }> = [
    { icon: Landmark, name: "Fedlex", detail: "Federal statutes, article by article" },
    {
      icon: Gavel,
      name: "Swiss courts",
      detail: "Federal and cantonal decisions, via entscheidsuche.ch",
    },
    { icon: Scale, name: "HUDOC", detail: "European Court of Human Rights" },
  ];
  return (
    <section aria-label="Sources" className="border-y bg-card/50">
      <ul className="mx-auto grid max-w-6xl gap-px px-4 sm:grid-cols-3 sm:px-6">
        {sources.map((source) => (
          <li key={source.name} className="flex items-center gap-3 py-5">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl border bg-background text-primary-text">
              <source.icon className="size-[1.1rem]" aria-hidden />
            </span>
            <span>
              <span className="block text-sm font-semibold text-foreground">
                {source.name}
              </span>
              <span className="block text-sm text-muted-foreground">
                {source.detail}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function HowItWorks() {
  return (
    <section
      id="how-it-works"
      aria-labelledby="how-heading"
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-6"
    >
      <SectionHeading
        id="how-heading"
        eyebrow="How it works"
        title="Statutes and case law, together"
        lead="One question runs a whole research: the legal bases and their text, then the decisions that apply them — federal, cantonal and international — read and checked like a colleague would."
      />
      <ol className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {STEPS.map((step, index) => (
          <li
            key={step.title}
            className="group relative rounded-2xl border bg-card p-6 shadow-soft transition-shadow hover:shadow-elevated"
          >
            <div className="flex items-center justify-between">
              <span className="flex size-10 items-center justify-center rounded-xl bg-primary/15 text-primary-text ring-1 ring-inset ring-primary/25">
                <step.icon className="size-5" aria-hidden />
              </span>
              <span className="font-mono text-xs text-muted-foreground">
                0{index + 1}
              </span>
            </div>
            <h3 className="mt-5 text-base font-semibold text-foreground">
              {step.title}
            </h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
              {step.body}
            </p>
          </li>
        ))}
      </ol>

      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        {[
          {
            icon: Landmark,
            title: "Federal statutes with their text",
            body: "Provisions come from Fedlex, article by article: the memo quotes the text it relies on and links to the official version.",
          },
          {
            icon: Layers,
            title: "Every court level",
            body: "The Federal Supreme Court and the other federal courts, cantonal courts and the European Court of Human Rights, grouped by level in the memo.",
          },
          {
            icon: FileSearch,
            title: "Open any decision",
            body: "The full text opens at the quoted passage, with the decisions it cites, the decisions citing it and its appeal history.",
          },
        ].map((tile) => (
          <div
            key={tile.title}
            className="rounded-2xl border bg-linear-to-b from-card to-card/40 p-6"
          >
            <tile.icon className="size-5 text-primary-text" aria-hidden />
            <h3 className="mt-4 text-base font-semibold text-foreground">
              {tile.title}
            </h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
              {tile.body}
            </p>
          </div>
        ))}
      </div>
    </section>
  );
}

function Verification() {
  return (
    <section
      id="verification"
      aria-labelledby="verification-heading"
      className="scroll-mt-20 border-y bg-card/40"
    >
      <div className="mx-auto grid max-w-6xl items-center gap-14 px-4 py-24 sm:px-6 lg:grid-cols-2">
        <div>
          <SectionHeading
            id="verification-heading"
            eyebrow="Verification"
            title="Every citation verified"
            lead="A research memo is only useful if you can rely on it. Before you see the memo, the assistant checks what it says against the sources it retrieved, and the memo reports what was checked."
          />
          <ul className="mt-8 space-y-3">
            {VERIFICATION_POINTS.map((point) => (
              <li key={point} className="flex gap-3 text-sm text-foreground">
                <BadgeCheck
                  className="mt-0.5 size-4.5 shrink-0 text-success"
                  aria-hidden
                />
                <span className="leading-relaxed">{point}</span>
              </li>
            ))}
          </ul>
        </div>
        <VerificationIllustration />
      </div>
    </section>
  );
}

function Practice() {
  return (
    <section
      id="practice"
      aria-labelledby="practice-heading"
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-6"
    >
      <SectionHeading
        id="practice-heading"
        eyebrow="For practice"
        title="Built for practice"
        lead="The answer comes first, then what you need to act on it: the memo reads in the order a lawyer works."
      />
      <ul className="mt-12 grid gap-px overflow-hidden rounded-2xl border bg-border sm:grid-cols-2 lg:grid-cols-3">
        {PRACTICE.map((feature) => (
          <li key={feature.title} className="bg-card p-6">
            <feature.icon className="size-5 text-primary-text" aria-hidden />
            <h3 className="mt-4 text-base font-semibold text-foreground">
              {feature.title}
            </h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
              {feature.body}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CorpusReview() {
  const steps: Array<{ icon: LucideIcon; title: string; body: string }> = [
    {
      icon: ScanSearch,
      title: "Boolean search",
      body: "Build a precise query over the decisions of the courts you choose.",
    },
    {
      icon: Network,
      title: "Clustering",
      body: "The results are grouped by topic on a map, each group labelled and summarised.",
    },
    {
      icon: MessageSquareText,
      title: "Questions over a selection",
      body: "Keep the decisions that matter and ask a question: one cited answer per decision.",
    },
  ];
  return (
    <section
      id="corpus-review"
      aria-labelledby="corpus-heading"
      className="mx-auto max-w-6xl scroll-mt-20 px-4 pb-24 sm:px-6"
    >
      <div className="grid gap-10 rounded-3xl border bg-muted/40 p-6 sm:p-10 lg:grid-cols-[1fr_1.4fr] lg:items-center">
        <SectionHeading
          id="corpus-heading"
          eyebrow="Also included"
          title="Corpus review"
          lead="When a question calls for a whole body of case law rather than a memo, review it decision by decision."
        />
        <ul className="grid gap-4 sm:grid-cols-3">
          {steps.map((step) => (
            <li key={step.title} className="rounded-2xl border bg-card p-5">
              <step.icon className="size-5 text-muted-foreground" aria-hidden />
              <h3 className="mt-3 text-sm font-semibold text-foreground">
                {step.title}
              </h3>
              <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
                {step.body}
              </p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function FinalCallToAction({ loginUrl }: { loginUrl: string }) {
  return (
    <section aria-labelledby="cta-heading" className="px-4 pb-24 sm:px-6">
      <div className="relative isolate mx-auto max-w-6xl overflow-hidden rounded-3xl bg-[hsl(224_32%_8%)] px-6 py-16 text-center shadow-elevated sm:px-12">
        <div
          aria-hidden
          className="absolute left-1/2 top-0 -z-10 h-72 w-2xl -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary/30 blur-3xl"
        />
        <div
          aria-hidden
          className="absolute inset-0 -z-10 opacity-40 bg-dot-grid mask-[radial-gradient(ellipse_at_center,black,transparent_70%)] [--foreground:0_0%_100%]"
        />
        <LogoMark className="mx-auto size-11" />
        <h2
          id="cta-heading"
          className="mx-auto mt-6 max-w-xl text-3xl font-semibold tracking-tight text-balance text-white sm:text-4xl"
        >
          Start with a question.
        </h2>
        <p className="mx-auto mt-3 max-w-lg text-base text-white/70">
          Sign in and ask it the way you would ask a colleague.
        </p>
        <Button asChild size="lg" className="mt-8">
          <a href={loginUrl}>
            Sign in <ArrowRight aria-hidden />
          </a>
        </Button>
      </div>
    </section>
  );
}

/** Public product page for Swiss lawyers; signed-in users land on research. */
export function LandingPage() {
  const { urls } = useAppContext();

  return (
    <div className="min-h-screen overflow-x-clip bg-background">
      <header className="sticky top-0 z-30 border-b border-transparent bg-background/75 backdrop-blur-xl backdrop-saturate-150 supports-[backdrop-filter]:bg-background/60">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-6 px-4 sm:px-6">
          <a href="#top" className="rounded-lg" aria-label="LiteRev Legal, top of the page">
            <Logo />
          </a>
          <nav aria-label="Sections" className="hidden md:block">
            <ul className="flex items-center gap-1">
              {SECTIONS.map((section) => (
                <li key={section.id}>
                  <a
                    href={`#${section.id}`}
                    className="rounded-md px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
                  >
                    {section.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <Button asChild size="sm" className="h-9 px-4">
              <a href={urls.login}>Sign in</a>
            </Button>
          </div>
        </div>
      </header>

      <main id="top">
        <Hero loginUrl={urls.login} />
        <SourcesStrip />
        <HowItWorks />
        <Verification />
        <Practice />
        <CorpusReview />
        <FinalCallToAction loginUrl={urls.login} />
      </main>

      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-8 text-sm text-muted-foreground sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <Logo />
          <p className="max-w-md text-pretty sm:text-right">
            A research tool for legal professionals. It does not replace legal
            advice: check the sources before relying on them.
          </p>
        </div>
      </footer>
    </div>
  );
}
