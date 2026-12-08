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

const FIELDS = ["current_password", "new_password"] as const;

/** Change the password (or set one, for an account without). */
export function PasswordForm({ hasPassword }: { hasPassword: boolean }) {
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
        title: hasPassword ? "Password changed" : "Password set",
        description: "Use it the next time you sign in.",
      });
    });
  };

  return (
    <AccountSection
      id="password"
      icon={KeyRound}
      title="Password"
      description="At least 8 characters, not only digits, not a common password. Changing it signs you out of your other browsers and devices."
    >
      <form onSubmit={onSubmit} noValidate className="max-w-sm space-y-4">
        <FormErrors messages={form.formErrors} />
        {hasPassword ? (
          <FormField
            label="Current password"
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
          label="New password"
          name="new_password"
          password
          autoComplete="new-password"
          required
          value={next}
          onChange={(event) => setNext(event.target.value)}
          errors={form.fieldErrors("new_password")}
        />
        <FormField
          label="New password (again)"
          name="new_password2"
          password
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          errors={mismatch ? ["The two passwords differ."] : []}
        />
        <Button
          type="submit"
          disabled={
            form.pending || (hasPassword && !current) || !next || !confirmation
          }
        >
          {form.pending ? <Spinner className="size-4" /> : null}
          {hasPassword ? "Change password" : "Set password"}
        </Button>
      </form>
    </AccountSection>
  );
}
