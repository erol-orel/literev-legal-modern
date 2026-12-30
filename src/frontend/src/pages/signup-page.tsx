import { ArrowLeft, LockKeyhole, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { safeNext, signUp } from "@/api/auth";
import { AuthLayout } from "@/components/auth/auth-layout";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { LegalConsent } from "@/components/common/legal-links";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { rich } from "@/i18n/catalog";
import { authMessages } from "@/i18n/messages/auth";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

const FIELDS = ["email", "username", "password", "secret_code"] as const;

const LINK =
  "font-medium text-primary-text underline-offset-4 hover:underline";

/**
 * Sign-up, open only while the deployment has a sign-up code
 * (`SIGNUP_SECRET_CODE`) or paid access: a new user types the code the
 * administrator gave them, or, with paid access, may do without. The new account is signed in straight away, unless the deployment
 * wants its e-mail address confirmed first.
 */
export function SignupPage() {
  const { auth, billing } = useAppContext();
  const t = useT(authMessages);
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
        title={t("signupClosedTitle")}
        description={t("signupClosedDescription")}
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-muted text-muted-foreground">
          <LockKeyhole className="size-6" aria-hidden />
        </div>
        <Button asChild variant="outline" className="mt-6 w-full">
          <Link to={routes.login()}>
            <ArrowLeft aria-hidden />
            {t("backToSignIn")}
          </Link>
        </Button>
      </AuthLayout>
    );
  }

  if (confirmEmail) {
    return (
      <AuthLayout
        title={t("confirmEmailTitle")}
        description={rich(t("accountCreatedConfirm"), {
          email: (
            <span className="font-medium text-foreground">{email.trim()}</span>
          ),
        })}
      >
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary-text">
          <MailCheck className="size-6" aria-hidden />
        </div>
        <Button asChild variant="outline" className="mt-6 w-full">
          <Link to={routes.login()}>{t("goToSignIn")}</Link>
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
      title={t("signupTitle")}
      description={
        <>
          {t("alreadyHaveAccount")}{" "}
          <Link to={routes.login()} className={LINK}>
            {t("signIn")}
          </Link>
        </>
      }
    >
      <form className="space-y-5" onSubmit={onSubmit} noValidate>
        <FormErrors messages={form.formErrors} />
        <FormField
          label={t("email")}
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
          label={t("username")}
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
          label={t("password")}
          name="password"
          password
          autoComplete="new-password"
          required
          hint={t("passwordHint")}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          errors={form.fieldErrors("password")}
        />
        <FormField
          label={t("passwordAgain")}
          name="password2"
          password
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          errors={mismatch ? [t("passwordsDiffer")] : []}
        />
        <FormField
          label={t(auth.signupCodeRequired ? "signupCode" : "signupCodeOptional")}
          name="secret_code"
          autoComplete="off"
          spellCheck={false}
          required={auth.signupCodeRequired}
          hint={
            auth.signupCodeRequired
              ? t("signupCodeHint")
              : t("signupCodeOptionalHint", { count: billing.trialResearches })
          }
          value={secretCode}
          onChange={(event) => setSecretCode(event.target.value)}
          errors={form.fieldErrors("secret_code")}
        />
        <LegalConsent action="signup" />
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
            (auth.signupCodeRequired && !secretCode.trim())
          }
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          {t("createAccount")}
        </Button>
      </form>
    </AuthLayout>
  );
}
