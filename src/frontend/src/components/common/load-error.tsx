import { RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";

/**
 * A request that failed, or that polling gave up on: what could not be
 * read, why in plain words, and a retry (`retrying` while it runs).
 */
export function LoadError({
  title,
  error,
  children,
  retrying,
  onRetry,
  retryLabel,
  variant = "destructive",
  className,
}: {
  title: string;
  error?: unknown;
  /** Said instead of the error's message. */
  children?: ReactNode;
  retrying: boolean;
  onRetry: () => void;
  retryLabel?: string;
  variant?: "destructive" | "warning";
  className?: string;
}) {
  const t = useT();
  return (
    <Alert variant={variant} className={className}>
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
        <span>{children ?? errorMessage(error)}</span>
        <Button
          variant="outline"
          size="sm"
          disabled={retrying}
          onClick={onRetry}
        >
          {retrying ? (
            <Spinner className="size-3.5" />
          ) : (
            <RotateCcw className="size-3.5" aria-hidden />
          )}
          {retryLabel ?? t("retry")}
        </Button>
      </AlertDescription>
    </Alert>
  );
}
