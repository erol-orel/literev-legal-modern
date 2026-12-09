import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, ShieldCheck, Smartphone } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  activateTotp,
  deactivateTotp,
  getRecoveryCodes,
  getTotpSetup,
  listAuthenticators,
  regenerateRecoveryCodes,
  type Authenticators,
  type TotpSetup,
} from "@/api/auth";
import { AccountSection } from "@/components/account/account-section";
import { whileSignedIn } from "@/components/account/while-signed-in";
import { QrCode } from "@/components/account/qr-code";
import { RecoveryCodeList } from "@/components/account/recovery-codes";
import { useReauthentication } from "@/hooks/use-reauthentication";
import { FormErrors, FormField } from "@/components/auth/form-field";
import { useAuthForm } from "@/components/auth/use-auth-form";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/hooks/use-toast";
import { accountMessages } from "@/i18n/messages/account";
import { useT } from "@/i18n/use-t";
import { formatDate } from "@/lib/utils";

const AUTHENTICATORS_KEY = ["account", "authenticators"] as const;

/** A date allauth gives in seconds since the epoch. */
function formatSeconds(seconds: number | null): string {
  return seconds ? formatDate(new Date(seconds * 1000).toISOString()) : "—";
}

/** The secret in groups of four, as authenticator apps show it. */
function groupSecret(secret: string): string {
  return secret.replace(/(.{4})(?=.)/g, "$1 ");
}

type Stage =
  | { kind: "idle" }
  | { kind: "setup"; setup: TotpSetup }
  | { kind: "codes"; codes: string[]; fresh: boolean };

/**
 * Two-factor authentication: set up an authenticator app (QR code, then a
 * first code), see or renew the recovery codes, turn it off. Changes ask
 * for the password again (`useReauthentication`).
 */
export function TwoFactor() {
  const t = useT(accountMessages);
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { guard, dialog } = useReauthentication();
  const authenticators = useQuery({
    queryKey: AUTHENTICATORS_KEY,
    queryFn: () => whileSignedIn(listAuthenticators()),
  });
  const [stage, setStage] = useState<Stage>({ kind: "idle" });
  const [confirm, setConfirm] = useState<"off" | "regenerate" | null>(null);
  const start = useAuthForm([] as const);
  const action = useAuthForm([] as const);

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: AUTHENTICATORS_KEY });

  const beginSetup = () =>
    void start.run(async () => {
      const setup = await whileSignedIn(getTotpSetup());
      setStage({ kind: "setup", setup });
    });

  const showCodes = () =>
    void action.run(async () => {
      const codes = await guard(() => whileSignedIn(getRecoveryCodes()));
      setStage({ kind: "codes", codes: codes.unusedCodes, fresh: false });
    });

  const regenerate = () =>
    void action.run(async () => {
      setConfirm(null);
      const codes = await guard(() => whileSignedIn(regenerateRecoveryCodes()));
      setStage({ kind: "codes", codes: codes.unusedCodes, fresh: true });
      await refresh();
      toast({ variant: "success", title: t("newCodesCreated") });
    });

  const turnOff = () =>
    void action.run(async () => {
      setConfirm(null);
      await guard(() => whileSignedIn(deactivateTotp()));
      setStage({ kind: "idle" });
      await refresh();
      toast({
        variant: "success",
        title: t("twoFactorIsOff"),
        description: t("passwordOnly"),
      });
    });

  const data: Authenticators | undefined = authenticators.data;
  const on = Boolean(data?.totp);

  return (
    <AccountSection
      id="two-factor"
      icon={ShieldCheck}
      title={t("twoFactorTitle")}
      status={
        data ? (
          on ? (
            <Badge variant="success">{t("on")}</Badge>
          ) : (
            <Badge variant="muted">{t("off")}</Badge>
          )
        ) : null
      }
      description={t("twoFactorDescription")}
    >
      {authenticators.isPending ? (
        <Skeleton className="h-10 w-56" />
      ) : authenticators.isError ? (
        <FormErrors messages={[t("twoFactorFailed")]} />
      ) : stage.kind === "setup" ? (
        <TotpSetupPanel
          setup={stage.setup}
          activate={async (code) => {
            await guard(() => whileSignedIn(activateTotp(code)));
            const codes = await guard(() => whileSignedIn(getRecoveryCodes()));
            setStage({ kind: "codes", codes: codes.unusedCodes, fresh: true });
            await refresh();
            toast({ variant: "success", title: t("twoFactorIsOn") });
          }}
          onCancel={() => setStage({ kind: "idle" })}
        />
      ) : (
        <div className="space-y-5">
          {stage.kind === "codes" ? (
            <div className="space-y-3">
              {stage.fresh ? (
                <Alert variant="warning">
                  <ShieldCheck aria-hidden />
                  <AlertTitle>{t("saveCodesTitle")}</AlertTitle>
                  <AlertDescription>{t("saveCodesBody")}</AlertDescription>
                </Alert>
              ) : null}
              <RecoveryCodeList codes={stage.codes} />
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setStage({ kind: "idle" })}
              >
                {t("hideCodes")}
              </Button>
            </div>
          ) : null}

          <FormErrors messages={[...start.formErrors, ...action.formErrors]} />

          {on && data ? (
            <>
              <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-3">
                <div>
                  <dt className="text-muted-foreground">
                    {t("authenticatorApp")}
                  </dt>
                  <dd className="mt-0.5 font-medium">
                    {t("setUpOn", {
                      date: formatSeconds(data.totp?.createdAt ?? null),
                    })}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("lastUsed")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {formatSeconds(data.totp?.lastUsedAt ?? null)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("codesLeft")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {data.recoveryCodes
                      ? t("codesLeftCount", {
                          unused: data.recoveryCodes.unused,
                          total: data.recoveryCodes.total,
                        })
                      : t("none")}
                  </dd>
                </div>
              </dl>
              <div className="flex flex-wrap gap-2">
                {stage.kind !== "codes" ? (
                  <Button
                    variant="outline"
                    onClick={showCodes}
                    disabled={action.pending}
                  >
                    {t("showCodes")}
                  </Button>
                ) : null}
                <Button
                  variant="outline"
                  onClick={() => setConfirm("regenerate")}
                  disabled={action.pending}
                >
                  {t("newCodes")}
                </Button>
                <Button
                  variant="ghost"
                  className="text-destructive-text hover:bg-destructive/10 hover:text-destructive-text"
                  onClick={() => setConfirm("off")}
                  disabled={action.pending}
                >
                  {t("turnOff")}
                </Button>
                {action.pending ? <Spinner className="size-4 self-center" /> : null}
              </div>
            </>
          ) : (
            <Button onClick={beginSetup} disabled={start.pending}>
              {start.pending ? (
                <Spinner className="size-4" />
              ) : (
                <Smartphone aria-hidden />
              )}
              {t("setUpTwoFactor")}
            </Button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirm === "off"}
        title={t("turnOffTitle")}
        description={t("turnOffBody")}
        confirmLabel={t("turnOff")}
        destructive
        onConfirm={turnOff}
        onCancel={() => setConfirm(null)}
      />
      <ConfirmDialog
        open={confirm === "regenerate"}
        title={t("regenerateTitle")}
        description={t("regenerateBody")}
        confirmLabel={t("createNewCodes")}
        onConfirm={regenerate}
        onCancel={() => setConfirm(null)}
      />
      {dialog}
    </AccountSection>
  );
}

const CODE_FIELDS = ["code"] as const;

function TotpSetupPanel({
  setup,
  activate,
  onCancel,
}: {
  setup: TotpSetup;
  activate: (code: string) => Promise<void>;
  onCancel: () => void;
}) {
  const t = useT(accountMessages);
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);
  const form = useAuthForm(CODE_FIELDS);

  const copySecret = async () => {
    try {
      await navigator.clipboard.writeText(setup.secret);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // No clipboard: the key stays on screen to type.
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void form.run(() => activate(code));
  };

  return (
    <div className="grid gap-6 md:grid-cols-[auto_1fr]">
      <div className="space-y-3">
        <p className="text-sm font-medium">
          <span className="mr-2 inline-flex size-5 items-center justify-center rounded-full bg-primary/15 text-xs text-primary-text">
            1
          </span>
          {t("scanStep")}
        </p>
        <div className="w-fit rounded-xl border bg-white p-2 shadow-xs">
          <QrCode
            value={setup.url}
            label={t("qrLabel")}
            className="size-44"
          />
        </div>
        <div className="max-w-56 space-y-1.5">
          <p className="text-xs text-muted-foreground">
            {t("cannotScan")}
          </p>
          <div className="flex items-center gap-1">
            <code className="rounded-md bg-muted px-2 py-1 font-mono text-xs break-all">
              {groupSecret(setup.secret)}
            </code>
            <Button
              variant="ghost"
              size="icon"
              className="size-7 shrink-0"
              aria-label={t(copied ? "keyCopied" : "copyKey")}
              onClick={() => void copySecret()}
            >
              {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
            </Button>
          </div>
        </div>
      </div>

      <form onSubmit={onSubmit} noValidate className="max-w-xs space-y-4">
        <p className="text-sm font-medium">
          <span className="mr-2 inline-flex size-5 items-center justify-center rounded-full bg-primary/15 text-xs text-primary-text">
            2
          </span>
          {t("typeCodeStep")}
        </p>
        <FormErrors messages={form.formErrors} />
        <FormField
          label={t("sixDigitCode")}
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={10}
          className="font-mono text-base tracking-[0.3em]"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          errors={form.fieldErrors("code")}
        />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={form.pending || !code.trim()}>
            {form.pending ? <Spinner className="size-4" /> : null}
            {t("turnOn")}
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel}>
            {t("cancel")}
          </Button>
        </div>
      </form>
    </div>
  );
}
