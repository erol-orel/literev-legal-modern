import { Check, Copy, Download } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { accountMessages } from "@/i18n/messages/account";
import { useT } from "@/i18n/use-t";

/**
 * Recovery codes, each good for one sign-in when the authenticator app is
 * not at hand, with buttons to copy or download them.
 */
export function RecoveryCodeList({ codes }: { codes: string[] }) {
  const t = useT(accountMessages);
  const [copied, setCopied] = useState(false);
  const text = `${t("recoveryFileHeader")}\n\n${codes.join("\n")}\n`;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // No clipboard (insecure context): the codes stay on screen.
    }
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "literev-legal-recovery-codes.txt";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-3">
      <ul
        aria-label={t("recoveryCodes")}
        className="grid grid-cols-2 gap-x-6 gap-y-1.5 rounded-lg border bg-muted/40 px-4 py-3 font-mono text-sm tracking-wider sm:grid-cols-3"
      >
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={() => void copy()}>
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          {t(copied ? "copied" : "copy")}
        </Button>
        <Button variant="outline" size="sm" onClick={download}>
          <Download aria-hidden />
          {t("download")}
        </Button>
      </div>
    </div>
  );
}
