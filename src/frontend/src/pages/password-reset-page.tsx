import { ArrowLeft, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { requestPasswordReset } from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { routes } from "@/lib/routes";

const FIELDS = ["email"] as const;

/** Ask for a password-reset link by e-mail. */
export function PasswordResetPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const form = useAuthForm(FIELDS);

  if (sent) {
    return (
      <AuthLayout
        title="Check your e-mail"
        description={
          <>
            If <span className="font-medium text-foreground">{email.trim()}</span>{" "}
            belongs to an account, we have sent it a link to choose a new
            password. If it does not arrive within a few minutes, check your
            spam folder.
          </>
        }
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <MailCheck className="size-6" aria-hidden />
        </div>
        <Button asChild variant="outline" className="mt-6 w-full">
          <Link to={routes.login()}>
            <ArrowLeft aria-hidden />
            Back to sign in
          </Link>
        </Button>
      </AuthLayout>
    );
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(async () => {
      await requestPasswordReset(email);
      setSent(true);
    });
  };

  return (
    <AuthLayout
      title="Reset your password"
      description="Enter the e-mail address of your account and we will send you a link to choose a new password."
      footer={
        <Link
          to={routes.login()}
          className="inline-flex items-center gap-1.5 font-medium text-primary-text underline-offset-4 hover:underline"
        >
          <ArrowLeft className="size-3.5" aria-hidden />
          Back to sign in
        </Link>
      }
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <FormErrors messages={form.formErrors} />
        <FormField
          label="E-mail"
          name="email"
          type="email"
          autoComplete="email"
          required
          autoFocus
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          errors={form.fieldErrors("email")}
        />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={form.pending || !email.trim()}
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          Send reset link
        </Button>
      </form>
    </AuthLayout>
  );
}
