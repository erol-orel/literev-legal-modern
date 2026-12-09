import { KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";

import { changePassword } from "@/api/auth";
import { AccountSection } from "@/components/account/account-section";
import { whileSignedIn } from "@/components/account/while-signed-in";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/hooks/use-toast";
import { accountMessages } from "@/i18n/messages/account";
import { useT } from "@/i18n/use-t";

const FIELDS = ["current_password", "new_password"] as const;

/** Change the password (or set one, for an account without). */
export function PasswordForm({ hasPassword }: { hasPassword: boolean }) {
  const t = useT(accountMessages);
  const { toast } = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const form = useAuthForm(FIELDS);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (next !== confirmation) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    void form.run(async () => {
      await whileSignedIn(changePassword(hasPassword ? current : null, next));
      setCurrent("");
      setNext("");
      setConfirmation("");
      toast({
        variant: "success",
        title: t(hasPassword ? "passwordChanged" : "passwordSet"),
        description: t("useNextTime"),
      });
    });
  };

  return (
    <AccountSection
      id="password"
      icon={KeyRound}
      title={t("password")}
      description={t("passwordDescription")}
    >
      <form onSubmit={onSubmit} noValidate className="max-w-sm space-y-4">
        <FormErrors messages={form.formErrors} />
        {hasPassword ? (
          <FormField
            label={t("currentPassword")}
            name="current_password"
            password
            autoComplete="current-password"
            required
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
            errors={form.fieldErrors("current_password")}
          />
        ) : null}
        <FormField
          label={t("newPassword")}
          name="new_password"
          password
          autoComplete="new-password"
          required
          value={next}
          onChange={(event) => setNext(event.target.value)}
          errors={form.fieldErrors("new_password")}
        />
        <FormField
          label={t("newPasswordAgain")}
          name="new_password2"
          password
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          errors={mismatch ? [t("passwordsDiffer")] : []}
        />
        <Button
          type="submit"
          disabled={
            form.pending || (hasPassword && !current) || !next || !confirmation
          }
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          {t(hasPassword ? "changePassword" : "setPassword")}
        </Button>
      </form>
    </AccountSection>
  );
}
