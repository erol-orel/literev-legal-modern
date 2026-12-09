import { useQuery } from "@tanstack/react-query";
import { CircleCheck, LinkIcon, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";

import { checkEmailVerificationKey, verifyEmail } from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { rich } from "@/i18n/catalog";
import { authMessages } from "@/i18n/messages/auth";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

const FIELDS = [] as const;

/**
 * Confirm an e-mail address from the link allauth e-mailed. The address is
 * confirmed by a click, not by opening the link, so a mail scanner that
 * follows links cannot confirm it.
 */
export function ConfirmEmailPage() {
  const { key = "" } = useParams();
  const { user } = useAppContext();
  const t = useT(authMessages);
  const [done, setDone] = useState(false);
  const form = useAuthForm(FIELDS);

  const link = useQuery({
    queryKey: ["email-verification-key", key],
    queryFn: () => checkEmailVerificationKey(key),
    retry: false,
    staleTime: Infinity,
  });

  // Where to go next: the account page when signed in, else the sign-in.
  const onward = user.isAuthenticated ? (
    <Link to={routes.account}>{t("goToAccount")}</Link>
  ) : (
    <Link to={routes.login()}>{t("signIn")}</Link>
  );

  if (done) {
    return (
      <AuthLayout
        title={t("emailConfirmedTitle")}
        description={
          link.data
            ? rich(t("emailIsConfirmed"), {
                email: (
                  <span className="font-medium text-foreground">
                    {link.data}
                  </span>
                ),
              })
            : undefined
        }
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-success/10 text-success">
          <CircleCheck className="size-6" aria-hidden />
        </div>
        <Button asChild size="lg" className="mt-6 w-full">
          {onward}
        </Button>
      </AuthLayout>
    );
  }

  if (link.isPending) {
    return (
      <AuthLayout title={t("confirmEmailTitle")}>
        <div
          className="flex items-center gap-3 text-sm text-muted-foreground"
          role="status"
        >
          <Spinner className="size-4" />
          {t("checkingLink")}
        </div>
      </AuthLayout>
    );
  }

  if (link.isError) {
    return (
      <AuthLayout
        title={t("linkExpired")}
        description={t(
          user.isAuthenticated
            ? "confirmLinkInvalidSignedIn"
            : "confirmLinkInvalidSignedOut",
        )}
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-muted text-muted-foreground">
          <LinkIcon className="size-6" aria-hidden />
        </div>
        <Button asChild size="lg" className="mt-6 w-full">
          {onward}
        </Button>
      </AuthLayout>
    );
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(async () => {
      await verifyEmail(key);
      setDone(true);
    });
  };

  return (
    <AuthLayout
      title={t("confirmEmailTitle")}
      description={rich(t("confirmThatEmail"), {
        email: <span className="font-medium text-foreground">{link.data}</span>,
      })}
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <MailCheck className="size-6" aria-hidden />
        </div>
        <FormErrors messages={form.formErrors} />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={form.pending}
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          {t("confirm")}
        </Button>
      </form>
    </AuthLayout>
  );
}
