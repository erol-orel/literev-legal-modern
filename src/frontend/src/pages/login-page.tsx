import { ArrowLeft, MailCheck, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import {
  authenticateWithCode,
  safeNext,
  signIn,
  signOut,
  type SignInStep,
} from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { assignLocation } from "@/lib/navigation";
import { routes } from "@/lib/routes";

type Step = "password" | Exclude<SignInStep, "signedIn">;

/**
 * Sign-in: e-mail address or username and password, then the code of the
 * authenticator app for an account with two-factor authentication. A
 * successful sign-in opens `?next=` (a page of this site) or the research
 * page.
 */
export function LoginPage() {
  const { user, auth } = useAppContext();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [step, setStep] = useState<Step>("password");

  useEffect(() => {
    // Already signed in: nothing to do here.
    if (user.isAuthenticated) assignLocation(next);
  }, [user.isAuthenticated, next]);

  if (step === "mfa") {
    return <CodeStep next={next} onCancel={() => setStep("password")} />;
  }

  if (step === "verifyEmail") {
    return (
      <AuthLayout
        title="Confirm your e-mail address"
        description="This account's e-mail address is not confirmed yet. We have sent it a confirmation link: open it, then sign in."
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <MailCheck className="size-6" aria-hidden />
        </div>
        <Button
          variant="outline"
          className="mt-6 w-full"
          onClick={() => setStep("password")}
        >
          <ArrowLeft aria-hidden />
          Back to sign in
        </Button>
      </AuthLayout>
    );
  }

  return (
    <PasswordStep
      next={next}
      signupOpen={auth.signupOpen}
      onStep={(nextStep) => setStep(nextStep)}
    />
  );
}

const PASSWORD_FIELDS = ["username", "email", "password"] as const;

function PasswordStep({
  next,
  signupOpen,
  onStep,
}: {
  next: string;
  signupOpen: boolean;
  onStep: (step: Step) => void;
}) {
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const form = useAuthForm(PASSWORD_FIELDS);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(async () => {
      const step = await signIn(identifier, password);
      if (step === "signedIn") return next;
      onStep(step);
    });
  };

  return (
    <AuthLayout
      title="Sign in to LiteRev Legal"
      footer={
        signupOpen ? (
          <p>
            New to LiteRev Legal?{" "}
            <Link
              to={routes.signup}
              className="font-medium text-primary-text underline-offset-4 hover:underline"
            >
              Create an account
            </Link>
          </p>
        ) : null
      }
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <FormErrors messages={form.formErrors} />
        <FormField
          label="E-mail or username"
          name="login"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          autoFocus
          value={identifier}
          onChange={(event) => setIdentifier(event.target.value)}
          errors={[...form.fieldErrors("username"), ...form.fieldErrors("email")]}
        />
        <FormField
          label="Password"
          name="password"
          password
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          errors={form.fieldErrors("password")}
          action={
            <Link
              to={routes.passwordReset}
              className="text-xs font-medium text-primary-text underline-offset-4 hover:underline"
            >
              Forgot password?
            </Link>
          }
        />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={form.pending || !identifier.trim() || !password}
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}

const CODE_FIELDS = ["code"] as const;

function CodeStep({ next, onCancel }: { next: string; onCancel: () => void }) {
  const [code, setCode] = useState("");
  const form = useAuthForm(CODE_FIELDS);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(async () => {
      await authenticateWithCode(code);
      return next;
    });
  };

  const cancel = () => {
    // Drop the half-finished sign-in on the server too.
    void signOut().catch(() => undefined);
    onCancel();
  };

  return (
    <AuthLayout
      title="Two-factor authentication"
      description="Enter the 6-digit code from your authenticator app, or one of your recovery codes."
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <ShieldCheck className="size-6" aria-hidden />
        </div>
        <FormErrors messages={form.formErrors} />
        <FormField
          label="Authentication code"
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          autoFocus
          required
          maxLength={20}
          className="font-mono text-base tracking-[0.3em]"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          errors={form.fieldErrors("code")}
        />
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={form.pending || !code.trim()}
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          Verify and sign in
        </Button>
        <Button
          type="button"
          variant="ghost"
          className="w-full"
          onClick={cancel}
          disabled={form.pending}
        >
          <ArrowLeft aria-hidden />
          Use another account
        </Button>
      </form>
    </AuthLayout>
  );
}
