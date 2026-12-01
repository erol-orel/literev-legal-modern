import { useNavigate, useSearchParams } from "react-router-dom";

import { useCreateResearch } from "@/api/research";
import { PageHeader } from "@/components/common/page-header";
import { QuestionComposer } from "@/components/research/question-composer";
import { ResearchHistory } from "@/components/research/research-history";

/**
 * `/research` — the starting point of a signed-in lawyer's day: ask a
 * question in plain language, and find previous research below.
 * `?q=` pre-fills the question (used by "Edit question" on a failed run).
 */
export function ResearchPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const create = useCreateResearch();

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        title="Legal research"
        description="Ask a question in plain language. You get a memo with the statutes, federal, cantonal and ECHR case law, amounts, procedure and verified citations."
      />
      <div className="space-y-6">
        <QuestionComposer
          initialQuestion={searchParams.get("q") ?? ""}
          submitting={create.isPending}
          error={create.error}
          onEdit={create.reset}
          onSubmit={(submission) =>
            create.start(submission, (research) =>
              navigate(`/research/${research.id}/`),
            )
          }
        />
        <ResearchHistory />
      </div>
    </div>
  );
}
