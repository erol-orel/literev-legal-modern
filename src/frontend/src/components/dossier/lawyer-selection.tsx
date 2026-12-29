import type { Research } from "@/api/research";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { formatList } from "@/i18n/format";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";

/**
 * Said once a research run with the lawyer's selection ends: the decisions
 * marked « À lire » it could not find, hence never read. Nothing otherwise.
 */
export function SelectionNotFound({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const missing = research.result?.search_trace.lawyer?.not_found ?? [];
  if (missing.length === 0) return null;
  return (
    <Alert variant="warning">
      <AlertTitle>{t("selectionNotFound", { count: missing.length })}</AlertTitle>
      <AlertDescription>
        {t("selectionNotFoundBody", { decisions: formatList(missing) })}
      </AlertDescription>
    </Alert>
  );
}
