import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  AuthError,
  addEmailAddress,
  listEmailAddresses,
  makePrimaryEmail,
  removeEmailAddress,
  resendEmailVerification,
  type EmailAddress,
} from "@/api/auth";
import { AccountSection } from "@/components/account/account-section";
import { whileSignedIn } from "@/components/account/while-signed-in";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/hooks/use-toast";

const EMAILS_KEY = ["account", "emails"] as const;

const ADD_FIELDS = ["email"] as const;

/** The e-mail addresses of the account: confirm, make primary, add, remove. */
export function EmailAddresses() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const emails = useQuery({
    queryKey: EMAILS_KEY,
    queryFn: () => whileSignedIn(listEmailAddresses()),
  });
  const [newEmail, setNewEmail] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<EmailAddress | null>(null);
  const add = useAuthForm(ADD_FIELDS);

  const update = (list: EmailAddress[]) => {
    queryClient.setQueryData(EMAILS_KEY, list);
  };

  const failed = (error: unknown, fallback: string) => {
    let description = fallback;
    if (error instanceof AuthError) {
      description =
        error.status === 403 && error.errors.length === 0
          ? "A link went to this address a moment ago. Wait a few minutes before asking for another."
          : error.message;
    }
    toast({ variant: "destructive", title: "Not changed", description });
  };

  const act = async (email: string, action: () => Promise<void>) => {
    setBusy(email);
    try {
      await whileSignedIn(action());
    } catch (error) {
      failed(error, "Something went wrong. Try again.");
    } finally {
      setBusy(null);
    }
  };

  const resend = (email: string) =>
    act(email, async () => {
      await resendEmailVerification(email);
      toast({
        variant: "success",
        title: "Confirmation link sent",
        description: `Open the link sent to ${email} to confirm it.`,
      });
    });

  const makePrimary = (email: string) =>
    act(email, async () => {
      update(await makePrimaryEmail(email));
      toast({ variant: "success", title: "Primary address changed" });
    });

  const confirmRemove = async () => {
    if (!removing) return;
    const email = removing.email;
    await act(email, async () => {
      update(await removeEmailAddress(email));
      toast({ variant: "success", title: "Address removed" });
    });
    setRemoving(null);
  };

  const onAdd = (event: FormEvent) => {
    event.preventDefault();
    void add.run(async () => {
      update(await whileSignedIn(addEmailAddress(newEmail)));
      toast({
        variant: "success",
        title: "Address added",
        description: `Open the link sent to ${newEmail.trim()} to confirm it.`,
      });
      setNewEmail("");
    });
  };

  return (
    <AccountSection
      id="email"
      icon={Mail}
      title="E-mail addresses"
      description="Sign-in and password-reset e-mails go to your primary address. An address must be confirmed before it can be primary."
    >
      {emails.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-12 w-full" />
        </div>
      ) : emails.isError ? (
        <FormErrors messages={["Your e-mail addresses could not be loaded."]} />
      ) : emails.data.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
          No address on this account yet. Add one below, then open the link we
          send to confirm it.
        </p>
      ) : (
        <ul className="divide-y rounded-lg border">
          {emails.data.map((address) => (
            <li
              key={address.email}
              className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{address.email}</p>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {address.primary ? <Badge>Primary</Badge> : null}
                  {address.verified ? (
                    <Badge variant="success">Confirmed</Badge>
                  ) : (
                    <Badge variant="warning">Not confirmed</Badge>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {busy === address.email ? <Spinner className="size-4" /> : null}
                {!address.verified ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy !== null}
                    onClick={() => void resend(address.email)}
                  >
                    Send link again
                  </Button>
                ) : null}
                {address.verified && !address.primary ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy !== null}
                    onClick={() => void makePrimary(address.email)}
                  >
                    Make primary
                  </Button>
                ) : null}
                {!address.primary ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-destructive-text hover:bg-destructive/10 hover:text-destructive-text"
                    disabled={busy !== null}
                    onClick={() => setRemoving(address)}
                  >
                    Remove
                  </Button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={onAdd} noValidate className="mt-5 space-y-3">
        <FormErrors messages={add.formErrors} />
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="flex-1">
            <FormField
              label="Add an address"
              name="email"
              type="email"
              autoComplete="email"
              placeholder="name@example.ch"
              value={newEmail}
              onChange={(event) => setNewEmail(event.target.value)}
              errors={add.fieldErrors("email")}
            />
          </div>
          <Button
            type="submit"
            variant="outline"
            className="h-10 sm:mb-0"
            disabled={add.pending || !newEmail.trim()}
          >
            {add.pending ? <Spinner className="size-4" /> : <Plus aria-hidden />}
            Add
          </Button>
        </div>
      </form>

      <ConfirmDialog
        open={removing !== null}
        title="Remove this address?"
        description={
          removing
            ? `${removing.email} will no longer receive e-mails for this account, nor can it be used to sign in.`
            : undefined
        }
        confirmLabel="Remove"
        destructive
        loading={removing !== null && busy === removing.email}
        onConfirm={() => void confirmRemove()}
        onCancel={() => setRemoving(null)}
      />
    </AccountSection>
  );
}
