import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";

/** One block of the account page: an icon, a title, then its content. */
export function AccountSection({
  id,
  icon: Icon,
  title,
  description,
  status,
  children,
}: {
  id: string;
  icon: LucideIcon;
  title: string;
  description: ReactNode;
  /** A badge beside the title (e.g. « On »). */
  status?: ReactNode;
  children: ReactNode;
}) {
  const headingId = `${id}-title`;
  return (
    <Card
      id={id}
      aria-labelledby={headingId}
      className="scroll-mt-24 overflow-hidden"
      role="region"
    >
      <div className="flex flex-col gap-4 border-b bg-muted/30 px-5 py-4 sm:flex-row sm:items-start sm:px-6">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary-text ring-1 ring-inset ring-primary/20">
          <Icon className="size-[1.1rem]" aria-hidden />
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 id={headingId} className="text-base font-semibold tracking-tight">
              {title}
            </h2>
            {status}
          </div>
          <p className="text-sm leading-relaxed text-muted-foreground">
            {description}
          </p>
        </div>
      </div>
      <div className="px-5 py-5 sm:px-6">{children}</div>
    </Card>
  );
}
