import { KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";

import { reauthenticate } from "@/api/auth";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { accountMessages } from "@/i18n/messages/account";
import { useT } from "@/i18n/use-t";

const FIELDS = ["password"] as const;

/** Asks for the password again before a sensitive change (`useReauthentication`). */
export function ReauthenticationDialog({
  open,
  onConfirmed,
  onCancel,
}: {
  open: boolean;
  onConfirmed: () => void;
  onCancel: () => void;
}) {
  const t = useT(accountMessages);
  const [password, setPassword] = useState("");
  const form = useAuthForm(FIELDS);

  const close = () => {
    setPassword("");
    form.reset();
    onCancel();
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(async () => {
      await reauthenticate(password);
      setPassword("");
      onConfirmed();
    });
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent className="max-w-md">
        <form onSubmit={onSubmit} noValidate className="space-y-5">
          <DialogHeader>
            <div className="mb-2 flex size-10 items-center justify-center rounded-lg bg-primary/10 text-primary-text">
              <KeyRound className="size-5" aria-hidden />
            </div>
            <DialogTitle>{t("confirmItsYou")}</DialogTitle>
            <DialogDescription>{t("reauthDescription")}</DialogDescription>
          </DialogHeader>
          <FormErrors messages={form.formErrors} />
          <FormField
            label={t("password")}
            name="password"
            password
            autoComplete="current-password"
            autoFocus
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            errors={form.fieldErrors("password")}
          />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={form.pending || !password}>
              {form.pending ? <Spinner className="size-4" /> : null}
              {t("confirm")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
