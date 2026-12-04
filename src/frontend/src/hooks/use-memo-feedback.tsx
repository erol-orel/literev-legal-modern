import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  type ReactNode,
} from "react";

import {
  EMPTY_FEEDBACK,
  researchKeys,
  useResearchFeedback,
  useSaveFeedback,
  type ResearchFeedback,
  type ResearchFeedbackInput,
} from "@/api/research";
import { useToast } from "@/hooks/use-toast";
import { errorMessage } from "@/lib/errors";

interface MemoFeedback {
  feedback: ResearchFeedback;
  /** Change part of the feedback; the rest is kept as it is. */
  save: (change: Partial<ResearchFeedbackInput>) => void;
}

const MemoFeedbackContext = createContext<MemoFeedback | null>(null);

/**
 * Loads the lawyer's feedback on a completed memo and lets the memo's parts
 * change it (the rating panel, "not relevant" on each decision). Until the
 * feedback is loaded nothing offers to change it: a save replaces the whole
 * object, so it must start from what the server has.
 */
export function MemoFeedbackProvider({
  researchId,
  children,
}: {
  researchId: number;
  children: ReactNode;
}) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const query = useResearchFeedback(researchId);
  const { mutate } = useSaveFeedback(researchId);

  const save = useCallback(
    (change: Partial<ResearchFeedbackInput>) => {
      // The cache holds every change made so far, saved or not.
      const current =
        queryClient.getQueryData<ResearchFeedback>(
          researchKeys.feedback(researchId),
        ) ?? EMPTY_FEEDBACK;
      mutate(
        {
          rating: current.rating,
          comment: current.comment,
          not_relevant: current.not_relevant,
          ...change,
        },
        {
          onError: (error) =>
            toast({
              variant: "destructive",
              title: "Feedback not saved",
              description: errorMessage(error, "Please try again."),
            }),
        },
      );
    },
    [mutate, queryClient, researchId, toast],
  );

  const feedback = query.data;
  const value = useMemo(
    () => (feedback ? { feedback, save } : null),
    [feedback, save],
  );
  return (
    <MemoFeedbackContext.Provider value={value}>
      {children}
    </MemoFeedbackContext.Provider>
  );
}

/** The memo's feedback, or null outside a provider or before it loaded. */
export function useMemoFeedback(): MemoFeedback | null {
  return useContext(MemoFeedbackContext);
}
