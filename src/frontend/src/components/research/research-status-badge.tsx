import { CheckCircle2, Hourglass, Loader2, XCircle } from "lucide-react";

import type { ResearchStatus } from "@/api/research";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

const CONFIG: Record<
  ResearchStatus,
  {
    label: string;
    variant: "muted" | "default" | "success" | "destructive";
    icon: typeof Hourglass;
  }
> = {
  pending: { label: "Queued", variant: "muted", icon: Hourglass },
  running: { label: "Running", variant: "default", icon: Loader2 },
  completed: { label: "Completed", variant: "success", icon: CheckCircle2 },
  failed: { label: "Failed", variant: "destructive", icon: XCircle },
};

export function ResearchStatusBadge({
  status,
  className,
}: {
  status: ResearchStatus;
  className?: string;
}) {
  const config = CONFIG[status];
  const Icon = config.icon;
  return (
    <Badge variant={config.variant} className={cn("shrink-0", className)}>
      <Icon
        className={cn("size-3", status === "running" && "animate-spin")}
        aria-hidden
      />
      {config.label}
    </Badge>
  );
}
