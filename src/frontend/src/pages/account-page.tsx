import { useQuery } from "@tanstack/react-query";

import { getSessionUser } from "@/api/auth";
import { whileSignedIn } from "@/components/account/while-signed-in";
import { EmailAddresses } from "@/components/account/email-addresses";
import { PasswordForm } from "@/components/account/password-form";
import { TwoFactor } from "@/components/account/two-factor";
import { LegalLinks } from "@/components/common/legal-links";
import { PageHeader } from "@/components/common/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { rich } from "@/i18n/catalog";
import { accountMessages } from "@/i18n/messages/account";
import { useT } from "@/i18n/use-t";

/** The signed-in user's account: e-mail addresses, password, two-factor authentication. */
export function AccountPage() {
  const t = useT(accountMessages);
  useDocumentTitle(t("accountTitle"));
  const session = useQuery({
    queryKey: ["account", "session"],
    queryFn: () => whileSignedIn(getSessionUser()),
  });

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title={t("accountTitle")}
        description={
          session.data ? (
            <>
              {rich(t("accountSignedInAs"), {
                user: (
                  <span className="font-medium text-foreground">
                    {session.data.username || session.data.display}
                  </span>
                ),
              })}
              {session.data.email ? ` · ${session.data.email}` : null}
            </>
          ) : (
            t("accountDescription")
          )
        }
      />
      <div className="space-y-6">
        <TwoFactor />
        <EmailAddresses />
        {session.isPending ? (
          <Skeleton className="h-48 w-full rounded-xl" />
        ) : (
          <PasswordForm hasPassword={session.data?.hasUsablePassword ?? true} />
        )}
        <LegalLinks />
      </div>
    </div>
  );
}
