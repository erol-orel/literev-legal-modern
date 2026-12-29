import { FileQuestion } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { common } from "@/i18n/messages/common";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/** What an address that names no page shows (Django answers it with 404). */
export function NotFoundPage() {
  const t = useT(common);
  return (
    <main className="mx-auto max-w-2xl px-4 py-24">
      <EmptyState
        icon={FileQuestion}
        heading="h1"
        title={t("pageNotFound")}
        description={t("pageNotFoundHint")}
        action={
          <Button asChild>
            <Link to={routes.home}>{t("goToStart")}</Link>
          </Button>
        }
      />
    </main>
  );
}
