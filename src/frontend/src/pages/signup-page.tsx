import { ArrowLeft, LockKeyhole, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { safeNext, signUp } from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { routes } from "@/lib/routes";

const FIELDS = ["email", "username", "password", "secret_code"] as const;

const LINK =
  "font-medium text-primary-text underline-offset-4 hover:underline";

/**
 * Sign-up, open only while the deployment has a sign-up code
 * (`SIGNUP_SECRET_CODE`): a new user types the code the administrator gave
 * them. The new account is signed in straight away, unless the deployment
 * wants its e-mail address confirmed first.
 */
export function SignupPage() {
  const { auth } = useAppContext();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [secretCode, setSecretCode] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const [confirmEmail, setConfirmEmail] = useState(false);
  const form = useAuthForm(FIELDS);

  if (!auth.signupOpen) {
    return (
      <AuthLayout
        title="Sign-up is closed"
        description="New accounts need a sign-up code from your administrator, and none is available at the moment. Ask your administrator for access."
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-muted text-muted-foreground">
          <LockKeyhole className="size-6" aria-hidden />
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

  if (confirmEmail) {
    return (
      <AuthLayout
        title="Confirm your e-mail address"
        description={
          <>
            Your account is created. We have sent a confirmation link to{" "}
            <span className="font-medium text-foreground">{email.trim()}</span>
            : open it, then sign in.
          </>
        }
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <MailCheck className="size-6" aria-hidden />
        </div>
        <Button asChild variant="outline" className="mt-6 w-full">
          <Link to={routes.login()}>Go to sign in</Link>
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
      const step = await signUp({ email, username, password, secretCode });
      if (step === "verifyEmail") {
        setConfirmEmail(true);
        return;
      }
      return next;
    });
  };

  return (
    <AuthLayout
      title="Create an account"
      description={
        <>
          Already have an account?{" "}
          <Link to={routes.login()} className={LINK}>
            Sign in
          </Link>
        </>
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
        <FormField
          label="Username"
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          errors={form.fieldErrors("username")}
        />
        <FormField
          label="Password"
          name="password"
          password
          autoComplete="new-password"
          required
          hint="At least 8 characters, not only digits, not a common password."
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          errors={form.fieldErrors("password")}
        />
        <FormField
          label="Password (again)"
          name="password2"
          password
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          errors={mismatch ? ["The two passwords differ."] : []}
        />
        <FormField
          label="Sign-up code"
          name="secret_code"
          autoComplete="off"
          spellCheck={false}
          required
          hint="The code your administrator gave you."
          value={secretCode}
          onChange={(event) => setSecretCode(event.target.value)}
          errors={form.fieldErrors("secret_code")}
        />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={
            form.pending ||
            !email.trim() ||
            !username.trim() ||
            !password ||
            !confirmation ||
            !secretCode.trim()
          }
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
