import type { StatuteArticle } from "@/api/research";

/** Structured article text from the statute API (paragraphs and letters). */
export function StatuteParagraphs({ article }: { article: StatuteArticle }) {
  if (article.paragraphs.length === 0) {
    return <p className="whitespace-pre-line">{article.text}</p>;
  }
  return (
    <div className="space-y-2">
      {article.paragraphs.map((paragraph, index) => (
        <div key={`${paragraph.number}-${index}`}>
          <p>
            {paragraph.number && (
              <sup className="mr-1 font-sans text-[0.7rem] font-semibold text-muted-foreground">
                {paragraph.number}
              </sup>
            )}
            {paragraph.text}
          </p>
          {paragraph.letters.length > 0 && (
            <ul className="mt-1 space-y-0.5 pl-5">
              {paragraph.letters.map(([letter, text]) => (
                <li key={letter} className="flex gap-1.5">
                  <span className="shrink-0 font-sans text-xs font-semibold text-muted-foreground">
                    {letter}.
                  </span>
                  <span>{text}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}
