import { useQuery } from "@tanstack/react-query";

import { getSessionUser } from "@/api/auth";
import { whileSignedIn } from "@/components/account/while-signed-in";
import { EmailAddresses } from "@/components/account/email-addresses";
import { PasswordForm } from "@/components/account/password-form";
import { TwoFactor } from "@/components/account/two-factor";
import { PageHeader } from "@/components/common/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { useDocumentTitle } from "@/hooks/use-document-title";

/** The signed-in user's account: e-mail addresses, password, two-factor authentication. */
export function AccountPage() {
  useDocumentTitle("Account");
  const session = useQuery({
    queryKey: ["account", "session"],
    queryFn: () => whileSignedIn(getSessionUser()),
  });

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title="Account"
        description={
          session.data ? (
            <>
              Signed in as{" "}
              <span className="font-medium text-foreground">
                {session.data.username || session.data.display}
              </span>
              {session.data.email ? ` · ${session.data.email}` : null}
            </>
          ) : (
            "Your e-mail addresses, password and two-factor authentication."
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
      </div>
    </div>
  );
}
