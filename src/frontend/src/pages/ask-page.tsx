import { ArrowLeft } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { AskPanel } from "@/components/rag/ask-panel";
import { Button } from "@/components/ui/button";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * `/project/:id/ask/[:ragId]` — the questions over a project's selection,
 * reached from the selection page; the dossier's « Analyse » tab shows the
 * same panel.
 */
export function AskPage() {
  const t = useT(corpusMessages);
  const { projectId = "", ragId } = useParams();
  const navigate = useNavigate();
  useDocumentTitle(t("askTitle"));

  return (
    <AskPanel
      projectId={projectId}
      ragId={ragId}
      ragHref={(id) => routes.ask(projectId, id)}
      onOpenRag={(id) => navigate(routes.ask(projectId, id))}
      header={(context) => (
        <PageHeader
          breadcrumb={
            <Button asChild variant="ghost" size="sm" className="-ml-2 h-7">
              <Link to={routes.project(projectId)}>
                <ArrowLeft className="size-4" /> {t("backToProject")}
              </Link>
            </Button>
          }
          title={t("askTitle")}
          description={t("selectedDocuments", {
            count: context.number_documents,
            name: context.project.name,
          })}
        />
      )}
    />
  );
}
