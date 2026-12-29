import type { TextKey } from "@/i18n/catalog";
import type { corpusMessages } from "@/i18n/messages/corpus";

/** The step of a pipeline that stopped on an error (`tasks.FAILED_STEP`). */
const FAILED_STEP = "failed";

/** Whether a project's pipeline failed: neither finished nor running. */
export function projectFailed(project: {
  step: string;
  is_finish: boolean;
}): boolean {
  return !project.is_finish && project.step === FAILED_STEP;
}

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
    case FAILED_STEP:
      return "stepFailed";
    default:
      return "stepRunning";
  }
}
