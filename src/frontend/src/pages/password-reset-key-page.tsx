import { useQuery } from "@tanstack/react-query";
import { CircleCheck, LinkIcon } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";

import { checkPasswordResetKey, resetPassword } from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { routes } from "@/lib/routes";

const FIELDS = ["password"] as const;

/** Choose a new password from the link of a password-reset e-mail. */
export function PasswordResetKeyPage() {
  const { key = "" } = useParams();
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const [done, setDone] = useState(false);
  const form = useAuthForm(FIELDS);

  const link = useQuery({
    queryKey: ["password-reset-key", key],
    queryFn: () => checkPasswordResetKey(key),
    retry: false,
    staleTime: Infinity,
  });

  if (done) {
    return (
      <AuthLayout
        title="Your password has changed"
        description="Sign in with your new password."
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-success/10 text-success">
          <CircleCheck className="size-6" aria-hidden />
        </div>
        <Button asChild size="lg" className="mt-6 w-full">
          <Link to={routes.login()}>Sign in</Link>
        </Button>
      </AuthLayout>
    );
  }

  if (link.isPending) {
    return (
      <AuthLayout title="Choose a new password">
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
        description="The password reset link is invalid or has already been used. Ask for a new one."
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-muted text-muted-foreground">
          <LinkIcon className="size-6" aria-hidden />
        </div>
        <Button asChild size="lg" className="mt-6 w-full">
          <Link to={routes.passwordReset}>Send a new link</Link>
        </Button>
      </AuthLayout>
    );
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (password !== confirmation) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    void form.run(async () => {
      await resetPassword(key, password);
      setDone(true);
    });
  };

  const account = link.data.email || link.data.username;

  return (
    <AuthLayout
      title="Choose a new password"
      description={
        account ? (
          <>
            For the account{" "}
            <span className="font-medium text-foreground">{account}</span>.
          </>
        ) : undefined
      }
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <FormErrors messages={form.formErrors} />
        <FormField
          label="New password"
          name="password"
          password
          autoComplete="new-password"
          required
          autoFocus
          hint="At least 8 characters, not only digits, not a common password."
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          errors={form.fieldErrors("password")}
        />
        <FormField
          label="New password (again)"
          name="password2"
          password
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          errors={mismatch ? ["The two passwords differ."] : []}
        />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={form.pending || !password || !confirmation}
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          Change password
        </Button>
      </form>
    </AuthLayout>
  );
}
