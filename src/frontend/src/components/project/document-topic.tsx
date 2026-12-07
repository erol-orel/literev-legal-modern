import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/** UI copy of the document topic block, in one place for translation. */
const TEXT = {
  keywords: "Keywords:",
  topicScore: "Topic score",
} as const;

/**
 * A document's cluster on the table-selection page: the topic badge (the
 * cluster's label, or its keywords when it has none), the document's topic
 * score and, under a label, the keywords as visible secondary text so they
 * reach keyboard, touch and screen-reader users too.
 */
export function DocumentTopic({
  topic,
  keywords,
  color,
  score,
}: {
  topic?: string;
  /** Empty when the badge already shows the keywords. */
  keywords?: string;
  color?: string;
  score?: number;
}) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={cn(
            "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium text-foreground",
            !color && "bg-muted",
          )}
          // The cluster's map colour (a hex value), at half opacity.
          style={color ? { backgroundColor: `${color}80` } : undefined}
        >
          {topic}
        </span>
        <Badge variant="muted">
          {TEXT.topicScore} {Number(score || 0).toFixed(1)}%
        </Badge>
      </div>
      {keywords && (
        <p className="text-xs text-muted-foreground">
          <span className="font-semibold">{TEXT.keywords}</span> {keywords}
        </p>
      )}
    </div>
  );
}
