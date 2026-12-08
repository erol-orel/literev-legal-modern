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
    <Link to={routes.account}>Go to your account</Link>
  ) : (
    <Link to={routes.login()}>Sign in</Link>
  );

  if (done) {
    return (
      <AuthLayout
        title="E-mail address confirmed"
        description={
          link.data ? (
            <>
              <span className="font-medium text-foreground">{link.data}</span>{" "}
              is confirmed.
            </>
          ) : undefined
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
      <AuthLayout title="Confirm your e-mail address">
        <div
          className="flex items-center gap-3 text-sm text-muted-foreground"
          role="status"
        >
          <Spinner className="size-4" />
          Checking the link…
        </div>
      </AuthLayout>
    );
  }

  if (link.isError) {
    return (
      <AuthLayout
        title="This link has expired"
        description={
          user.isAuthenticated
            ? "The confirmation link is invalid, has expired or has already been used. Send a new one from your account page."
            : "The confirmation link is invalid, has expired or has already been used. Sign in, then send a new one from your account page."
        }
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
      title="Confirm your e-mail address"
      description={
        <>
          Confirm that{" "}
          <span className="font-medium text-foreground">{link.data}</span> is
          your e-mail address.
        </>
      }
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
          Confirm
        </Button>
      </form>
    </AuthLayout>
  );
}
