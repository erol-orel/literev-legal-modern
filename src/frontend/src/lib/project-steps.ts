import type { TextKey } from "@/i18n/catalog";
import type { corpusMessages } from "@/i18n/messages/corpus";

/**
 * The catalog key naming a project's step: the API sends the step's code
 * (`Project.step`) and the interface words it in the user's language.
 * Unknown codes read as « in progress »; a finished project as « finished ».
 */
export function projectStepKey(project: {
  step: string;
  is_finish: boolean;
}): TextKey<typeof corpusMessages> {
  if (project.is_finish || !project.step) return "stepFinished";
  switch (project.step) {
    case "getting_documents":
      return "stepCollecting";
    case "preparing":
      return "stepPreparing";
    case "themes":
    case "clustering":
    case "plotting":
      return "stepThemes";
    case "question-answering":
      return "stepAsking";
    default:
      return "stepRunning";
  }
}
