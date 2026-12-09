import { CheckCircle2, Hourglass, Loader2, XCircle } from "lucide-react";

import type { ResearchStatus } from "@/api/research";
import { Badge } from "@/components/ui/badge";
import type { TextKey } from "@/i18n/catalog";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { cn } from "@/lib/utils";

const CONFIG: Record<
  ResearchStatus,
  {
    label: TextKey<typeof researchMessages>;
    variant: "muted" | "default" | "success" | "destructive";
    icon: typeof Hourglass;
  }
> = {
  pending: { label: "statusPending", variant: "muted", icon: Hourglass },
  running: { label: "statusRunning", variant: "default", icon: Loader2 },
  completed: {
    label: "statusCompleted",
    variant: "success",
    icon: CheckCircle2,
  },
  failed: { label: "statusFailed", variant: "destructive", icon: XCircle },
};

export function ResearchStatusBadge({
  status,
  className,
}: {
  status: ResearchStatus;
  className?: string;
}) {
  const t = useT(researchMessages);
  const config = CONFIG[status];
  const Icon = config.icon;
  return (
    <Badge variant={config.variant} className={cn("shrink-0", className)}>
      <Icon
        className={cn("size-3", status === "running" && "animate-spin")}
        aria-hidden
      />
      {t(config.label)}
    </Badge>
  );
}
